"""Offline publication checks, including the bytes and headers seen by the browser."""

import gzip
import io
import json
from contextlib import closing
from hashlib import sha256

import boto3
import httpx
import publish_r2 as publisher
import pytest
from botocore.exceptions import ClientError
from botocore.httpsession import URLLib3Session

POINTER = "manifest-3.json"
BASE = "https://data.spicygov.ai/refspec-explorer/"
ORIGIN = "https://ref.formspec.org"
LISTS = "v3/lists.bin"
GRAPH = "v3/ideas-abcdef12/graph.bin"
CRITICAL = {LISTS, "v3/len.bin", "v3/ties-12345678.bin", GRAPH, "v3/ideas-abcdef12/paths.bin"}
SHARDS = [f"v3/k/{n:02}.bin" for n in range(16)]
BINARY = {"ContentType": "application/octet-stream", "CacheControl": "public, max-age=31536000, immutable"}
JSON = {"ContentType": "application/json", "CacheControl": "no-cache"}


def write_shards(root, names):
    for rel in names:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(rel.encode(), mtime=0))


@pytest.fixture
def site(tmp_path):
    manifest = {
        "format": 3,
        "version": "v3",
        "ties": "ties-12345678",
        "ideas": {"at": "ideas-abcdef12", "graph": "graph"},
    }
    (tmp_path / POINTER).write_text(json.dumps(manifest, indent=2))
    write_shards(tmp_path, CRITICAL.union(SHARDS))
    (tmp_path / "old").mkdir()
    (tmp_path / "old/lists.bin").write_bytes(b"stale")
    return tmp_path


class ShortReads(io.BytesIO):
    def read(self, size=-1):
        assert 0 < size <= 1024 * 1024, "Readback must stream"
        return super().read(min(7, size))


class FakeR2:
    def __init__(self, bucket="spicy-regs", prefix="refspec-explorer", pointer=POINTER, base=BASE):
        self.bucket = bucket
        self.prefix = prefix + "/"
        self.pointer = pointer
        self.base = base
        self.objects = {}
        self.metadata = {}
        self.events = []
        self.bodies = []
        self.corrupt = None
        self.conditions = []

    def record(self, verb, bucket, key):
        assert bucket == self.bucket
        assert key.startswith(self.prefix) and ".." not in key
        rel = key.removeprefix(self.prefix)
        assert rel == self.pointer or rel.startswith("v3/")
        self.events.append((verb, rel))
        return rel

    @property
    def etag(self):
        return f'"{sha256(self.objects[self.pointer]).hexdigest()}"'

    def head_object(self, *, Bucket, Key):
        assert self.record("HEAD", Bucket, Key) == self.pointer
        if self.pointer not in self.objects:
            raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
        return {"ETag": self.etag}

    def put_object(self, *, Bucket, Key, Body, ContentType, CacheControl, IfNoneMatch=None, IfMatch=None):
        # No **kwargs: passing ContentEncoding (even None) fails the call.
        rel = self.record("PUT", Bucket, Key)
        metadata = {"ContentType": ContentType, "CacheControl": CacheControl}
        if rel == self.pointer:
            assert metadata == JSON
            assert (IfMatch is not None) != (IfNoneMatch == "*")
            self.conditions.append((IfMatch, IfNoneMatch))
        else:
            assert metadata == BINARY
            assert IfNoneMatch == "*" and IfMatch is None
        if (IfNoneMatch == "*" and rel in self.objects) or (
            IfMatch and (rel not in self.objects or IfMatch != self.etag)
        ):
            raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 412}}, "PutObject")
        self.objects[rel] = Body
        self.metadata[rel] = metadata

    def get_object(self, *, Bucket, Key):
        rel = self.record("GET", Bucket, Key)
        body = ShortReads(self.objects[rel] + (b"!" if rel == self.corrupt else b""))
        self.bodies.append(body)
        return {"Body": body, **self.metadata.get(rel, BINARY)}

    def public(self, request):
        assert request.method == "GET" and str(request.url).startswith(self.base)
        assert request.headers["Origin"] == ORIGIN and "RefSpec" in request.headers["User-Agent"]
        assert request.headers["Cache-Control"] == "no-cache"
        rel = str(request.url).removeprefix(self.base)
        if rel.endswith(".bin"):
            assert request.headers["Accept-Encoding"] == "gzip, deflate, br, zstd"
        self.events.append(("HTTPS", rel))
        metadata = self.metadata.get(rel, BINARY)
        headers = {
            "Access-Control-Allow-Origin": "*" if rel == self.pointer else ORIGIN,
            "Content-Type": metadata["ContentType"],
            "Cache-Control": metadata["CacheControl"],
        }
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(self.objects[rel]))

    def serve(self, monkeypatch):
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: self.public(request))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected remote access")

    for key in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(URLLib3Session, "send", unexpected)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", unexpected)


@pytest.fixture
def r2(monkeypatch):
    store = FakeR2()
    store.serve(monkeypatch)
    monkeypatch.setattr(publisher, "r2_client", lambda workers: store)
    return store


def test_botocore_sends_unwrapped_shards_without_content_encoding(monkeypatch):
    monkeypatch.setenv("R2_ENDPOINT", "https://r2.invalid")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "offline")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "offline")
    monkeypatch.setenv("AWS_REQUEST_CHECKSUM_CALCULATION", "when_supported")
    data = gzip.compress(b"lists", mtime=0)
    requests = []

    def inspect(self, request):
        assert request.headers["Content-Type"] == b"application/octet-stream"
        assert request.headers["If-None-Match"] == b"*"
        requests.append((request.headers, request.body.read()))
        raise RuntimeError("Stopped before network")

    monkeypatch.setattr(URLLib3Session, "send", inspect)
    default = boto3.client(
        "s3",
        endpoint_url="https://r2.invalid",
        region_name="auto",
        aws_access_key_id="offline",
        aws_secret_access_key="offline",
    )
    for client in (default, publisher.r2_client(workers=19)):
        with closing(client), pytest.raises(RuntimeError, match="Stopped before network"):
            client.put_object(
                Bucket="spicy-regs", Body=data, IfNoneMatch="*", **publisher.put_options("refspec-explorer", LISTS)
            )
    (wrapped, framed), (headers, body) = requests
    assert wrapped["Content-Encoding"] == b"aws-chunked"
    assert framed != data
    for field in ("Content-Encoding", "Transfer-Encoding", "X-Amz-Trailer"):
        assert field not in headers
    assert body == data


@pytest.mark.parametrize(("number", "workers"), [(2, 4), (3, 19)])
def test_cli_checks_every_readback_over_r2_and_https_before_creating_pointer(site, monkeypatch, number, workers):
    pointer = f"manifest-{number}.json"
    manifest = json.loads((site / POINTER).read_bytes())
    (site / POINTER).unlink()
    (site / pointer).write_text(json.dumps(manifest | {"format": number}, indent=2))
    r2 = FakeR2(pointer=pointer)
    r2.serve(monkeypatch)
    for key in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(key, key)

    def client(service, *, endpoint_url, region_name, aws_access_key_id, aws_secret_access_key, config):
        assert (service, endpoint_url, region_name) == ("s3", "R2_ENDPOINT", "auto")
        assert (aws_access_key_id, aws_secret_access_key) == ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
        assert config.max_pool_connections == max(10, workers)
        return r2

    monkeypatch.setattr(publisher.boto3, "client", client)
    publisher.main(["--data-dir", str(site), "--publish", "--workers", str(workers)])

    files = CRITICAL.union(SHARDS)
    readback = sorted(CRITICAL.union(SHARDS[::2]))
    count = len(files)
    assert set(r2.events[:count]) == {("PUT", rel) for rel in files}
    assert r2.events[count:] == [
        *(("GET", rel) for rel in readback),
        *(("HTTPS", rel) for rel in readback),
        ("HEAD", pointer),
        ("PUT", pointer),
        ("HTTPS", pointer),
    ]
    assert r2.conditions == [(None, "*")]
    assert r2.objects == {rel: (site / rel).read_bytes() for rel in files | {pointer}}
    assert all(body.closed for body in r2.bodies)


def test_dry_run_needs_no_credentials_or_remote_access(site, capsys):
    publisher.main(
        [
            "--data-dir",
            str(site),
            "--dry-run",
            "--prefix",
            "test/deploy",
            "--bucket",
            "staging",
            "--public-base",
            "  https://example.org/test/deploy  ",
        ]
    )
    out = capsys.readouterr().out
    assert "s3://staging/test/deploy/v3/: 21 immutable files" in out
    assert "Verify 13 files before switching https://example.org/test/deploy/manifest-3.json" in out
    assert "Dry run complete" in out


def test_update_uses_the_current_manifest_etag(site, r2):
    r2.objects[POINTER] = b"previous"
    prior = r2.etag
    publisher.main(["--data-dir", str(site), "--publish"])
    assert r2.conditions == [(prior, None)]
    assert r2.objects[POINTER] == (site / POINTER).read_bytes()


@pytest.mark.parametrize("existing", [True, False])
def test_concurrent_writer_wins_without_retry_or_public_manifest_check(site, r2, monkeypatch, existing):
    if existing:
        r2.objects[POINTER] = b"previous"
    condition = (r2.etag, None) if existing else (None, "*")
    head = r2.head_object

    def race(**kwargs):
        try:
            return head(**kwargs)
        finally:
            r2.objects[POINTER] = b"concurrent writer"

    monkeypatch.setattr(r2, "head_object", race)
    with pytest.raises(ClientError) as exc:
        publisher.main(["--data-dir", str(site), "--publish"])
    assert exc.value.response["ResponseMetadata"]["HTTPStatusCode"] == 412
    assert r2.conditions == [condition]
    assert r2.objects[POINTER] == b"concurrent writer"
    assert ("HTTPS", POINTER) not in r2.events


@pytest.mark.parametrize(
    ("flags", "condition"),
    [(["--expect-prior-etag", '"stale"'], ('"stale"', None)), (["--create-only"], (None, "*"))],
)
def test_explicit_precondition_conflict_never_uses_a_fresh_etag(site, r2, flags, condition):
    r2.objects[POINTER] = b"keep this version"
    with pytest.raises(ClientError) as exc:
        publisher.main(["--data-dir", str(site), "--publish", *flags])
    assert exc.value.response["ResponseMetadata"]["HTTPStatusCode"] == 412
    assert ("HEAD", POINTER) not in r2.events
    assert r2.conditions == [condition]
    assert r2.objects[POINTER] == b"keep this version"
    assert ("HTTPS", POINTER) not in r2.events


def test_only_a_missing_manifest_allows_creation_when_head_fails(r2, monkeypatch):
    key = r2.prefix + POINTER
    error = ClientError({"Error": {"Code": "NoSuchKey"}}, "HeadObject")

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(r2, "head_object", fail)
    assert publisher.pointer_condition(r2, r2.bucket, key, None, False) == {"IfNoneMatch": "*"}
    error = ClientError({"ResponseMetadata": {"HTTPStatusCode": 403}}, "HeadObject")
    with pytest.raises(ClientError) as exc:
        publisher.pointer_condition(r2, r2.bucket, key, None, False)
    assert exc.value is error
    monkeypatch.setattr(r2, "head_object", lambda **kwargs: {})
    with pytest.raises(ValueError, match="ETag"):
        publisher.pointer_condition(r2, r2.bucket, key, None, False)


@pytest.mark.parametrize(
    "bad",
    [
        {"ContentEncoding": "gzip"},
        {"ContentEncoding": None},
        {"ContentType": "application/gzip"},
        {"CacheControl": "no-cache"},
    ],
)
def test_header_guard_refuses_bad_bin_options_before_any_write(site, monkeypatch, bad):
    r2 = FakeR2()
    bundle = publisher.plan(site, "refspec-explorer")
    headers = publisher.object_headers
    monkeypatch.setattr(publisher, "object_headers", lambda rel: headers(rel) | bad)
    with pytest.raises(ValueError, match="without ContentEncoding"):
        publisher.plan(site, "refspec-explorer")
    with pytest.raises(ValueError, match="without ContentEncoding"):
        publisher.publish(r2, bundle, r2.bucket, "refspec-explorer", 1)
    assert not r2.events


def test_412_on_an_unsampled_shard_requires_identical_bytes(site, monkeypatch):
    r2 = FakeR2(bucket="other", prefix="staging/explorer", base="https://stage.example/explorer/")
    r2.serve(monkeypatch)
    bundle = publisher.plan(site, "staging/explorer")
    rel = SHARDS[1]
    assert rel not in bundle.readback
    r2.objects[rel] = (site / rel).read_bytes()
    r2.metadata[rel] = BINARY | {"ContentEncoding": None}
    publisher.publish(r2, bundle, r2.bucket, "staging/explorer", 2, public_base=r2.base)
    assert ("GET", rel) in r2.events
    assert r2.events[-2:] == [("PUT", POINTER), ("HTTPS", POINTER)]


def test_412_with_different_bytes_stops_immediately_and_preserves_both_objects(site):
    r2 = FakeR2()
    bundle = publisher.plan(site, "refspec-explorer")
    rel = next(iter(bundle.digests))
    prior = {rel: b"different bytes", POINTER: b"old pointer"}
    r2.objects.update(prior)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        publisher.publish(r2, bundle, r2.bucket, "refspec-explorer", 1)
    assert r2.events == [("PUT", rel), ("GET", rel)]
    assert r2.objects == prior
    assert r2.bodies[0].closed


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ContentEncoding", "gzip"),
        ("ContentEncoding", "aws-chunked"),
        ("ContentEncoding", ""),
        ("ContentType", "application/gzip"),
        ("CacheControl", "no-cache"),
        ("ContentType", None),
        ("CacheControl", None),
    ],
)
def test_412_with_identical_bytes_but_bad_metadata_preserves_pointer(site, r2, field, value):
    rel = SHARDS[1]  # Outside the sample, so only the 412 path can catch this.
    r2.objects[rel] = (site / rel).read_bytes()
    r2.objects[POINTER] = b"old pointer"
    r2.metadata[rel] = BINARY.copy()
    if value is None:
        del r2.metadata[rel][field]
    else:
        r2.metadata[rel][field] = value
    with pytest.raises(ValueError, match=field):
        publisher.main(["--data-dir", str(site), "--publish"])
    assert ("GET", rel) in r2.events
    assert all(name != POINTER for _, name in r2.events)
    assert r2.objects[POINTER] == b"old pointer"
    assert all(body.closed for body in r2.bodies)


@pytest.mark.parametrize(
    "response", [{"ResponseMetadata": {"HTTPStatusCode": 500}}, {"Error": {"Code": "InternalError"}}]
)
def test_non_conflict_upload_errors_are_preserved(site, r2, monkeypatch, response):
    error = ClientError(response, "PutObject")

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(r2, "put_object", fail)
    with pytest.raises(ClientError) as exc:
        publisher.main(["--data-dir", str(site), "--publish", "--workers", "1"])
    assert exc.value is error
    assert not r2.events


@pytest.mark.parametrize("rel", [*sorted(CRITICAL), SHARDS[2]])
def test_corrupt_readback_prevents_swap(site, rel):
    r2 = FakeR2()
    r2.corrupt = rel
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        publisher.publish(r2, publisher.plan(site, "refspec-explorer"), r2.bucket, "refspec-explorer", 3)
    assert POINTER not in r2.objects


@pytest.mark.parametrize("path", ["", "/absolute", "../other", "v/../other", "a..b", "v//other", r"v\other", "%2e%2e"])
def test_prefix_and_object_paths_must_be_confined(path):
    with pytest.raises(ValueError, match="Unsafe"):
        publisher.object_key(path, LISTS)
    with pytest.raises(ValueError, match="Unsafe"):
        publisher.object_key("refspec-explorer", path)


@pytest.mark.parametrize(
    "changes", [{"version": "../old"}, {"ties": "/elsewhere"}, {"ideas": {"at": "../old"}}, {"format": 2}]
)
def test_invalid_manifest_fails_before_connecting(site, changes):
    path = site / POINTER
    path.write_text(json.dumps(json.loads(path.read_bytes()) | changes))
    with pytest.raises(ValueError, match="Unsafe|format"):
        publisher.main(["--data-dir", str(site), "--publish"])


@pytest.mark.parametrize("number", [2, 3])
@pytest.mark.parametrize(
    ("named", "stored", "optional"),
    [
        ("", ".bin", "all"),
        (".bin", ".bin", "all"),
        ("", "", "all"),
        ("", ".bin", "paths-only"),
        ("", ".bin", "none"),
    ],
)
def test_plan_resolves_manifest_names_against_the_version_tree(tmp_path, number, named, stored, optional):
    pointer = f"manifest-{number}.json"
    version = "abc123"
    manifest = {"version": version}
    critical = {f"{version}/lists.bin"}
    if optional != "none":
        manifest["ideas"] = {"at": "topics"}
        critical.add(f"{version}/topics/paths.bin")
    if optional == "all":
        manifest.update(format=number, ties="links" + named)
        manifest["ideas"]["graph"] = "compact" + named
        critical.update({f"{version}/links{stored}", f"{version}/topics/compact{stored}", f"{version}/len.bin"})
    (tmp_path / pointer).write_text(json.dumps(manifest))
    extras = {f"{version}/k/{n:02}.bin" for n in range(16)}
    write_shards(tmp_path, critical | extras)
    bundle = publisher.plan(tmp_path, "refspec-explorer")
    assert bundle.pointer == pointer
    assert set(bundle.digests) == critical | extras
    assert critical <= set(bundle.readback)
    assert len(bundle.readback) == len(critical) + 8
    if optional == "all":
        (tmp_path / version / "topics" / ("compact" + stored)).unlink()
        with pytest.raises(ValueError, match="Missing Explorer data.*compact"):
            publisher.plan(tmp_path, "refspec-explorer")


@pytest.mark.parametrize(("number", "fmt"), [(0, False), (1, True), (2, True), (3, False), (2, 2.0), (3, 3.0)])
def test_manifest_format_requires_an_integer_even_when_values_compare_equal(site, number, fmt):
    (site / POINTER).unlink()
    (site / f"manifest-{number}.json").write_text(json.dumps({"version": "v3", "format": fmt}))
    with pytest.raises(ValueError, match="format"):
        publisher.plan(site, "refspec-explorer")


@pytest.mark.parametrize("number", ["00", "02", "03", "-1", "next", ""])
def test_manifest_numbers_are_canonical(site, number):
    (site / POINTER).rename(site / f"manifest-{number}.json")
    with pytest.raises(ValueError, match="regular manifest"):
        publisher.plan(site, "refspec-explorer")


@pytest.mark.parametrize("rel", sorted(CRITICAL - {"v3/len.bin"}))
def test_missing_referenced_file_stops_dry_run(site, rel):
    (site / rel).unlink()
    with pytest.raises(ValueError, match="Missing Explorer data"):
        publisher.main(["--data-dir", str(site), "--dry-run"])


def test_symlink_and_ambiguous_pointer_are_refused(site):
    (site / "v3/link").symlink_to(site / "old", target_is_directory=True)
    with pytest.raises(ValueError, match="regular file"):
        publisher.plan(site, "refspec-explorer")
    (site / "manifest-2.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="exactly one"):
        publisher.plan(site, "refspec-explorer")


def test_truncated_gzip_and_changes_after_validation_are_refused(site):
    bundle = publisher.plan(site, "refspec-explorer")
    path = site / LISTS
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match="Invalid gzip shard: .*lists.bin"):
        publisher.plan(site, "refspec-explorer")
    r2 = FakeR2()
    with pytest.raises(ValueError, match="changed after validation"):
        publisher.publish(r2, bundle, r2.bucket, "refspec-explorer", 2)
    assert LISTS not in r2.objects and POINTER not in r2.objects


@pytest.mark.parametrize(
    ("rel", "field", "value"),
    [
        (LISTS, "Content-Encoding", "gzip"),
        (GRAPH, "Content-Encoding", "br"),
        (SHARDS[2], "Content-Encoding", "zstd"),
        (LISTS, "Content-Encoding", ""),
        (LISTS, "Content-Type", "application/gzip"),
        (GRAPH, "Cache-Control", "no-cache"),
        (LISTS, "Access-Control-Allow-Origin", None),
        (LISTS, "HTTP 404", 404),
        (SHARDS[14], "SHA-256 mismatch", b"stale"),
        (POINTER, "Access-Control-Allow-Origin", None),
        (POINTER, "Access-Control-Allow-Origin", "https://wrong.example"),
        (POINTER, "Content-Type", "text/html"),
        (POINTER, "Cache-Control", "max-age=3600"),
        (POINTER, "SHA-256 mismatch", b"stale"),
    ],
)
def test_public_failure_stops_at_the_correct_side_of_the_swap(site, r2, monkeypatch, rel, field, value):
    r2.objects[POINTER] = b"previous"
    original = r2.public

    def public(request):
        response = original(request)
        if str(request.url) == BASE + rel:
            if field == "SHA-256 mismatch":
                response.stream = httpx.ByteStream(value)
            elif field == "HTTP 404":
                response.status_code = value
            elif value is None:
                del response.headers[field]
            else:
                response.headers[field] = value
        return response

    monkeypatch.setattr(r2, "public", public)
    with pytest.raises(ValueError, match=field):
        publisher.main(["--data-dir", str(site), "--publish"])
    assert r2.events[-1] == ("HTTPS", rel)
    if rel == POINTER:
        assert r2.objects[POINTER] == (site / POINTER).read_bytes()
    else:
        assert all(name != POINTER for _, name in r2.events)
        assert r2.objects[POINTER] == b"previous"


def test_staging_subdirectory_uses_its_own_public_url(site, r2):
    r2.prefix = "refspec-explorer/previews/pr-1/"
    r2.base = "https://stage.example/data/"
    publisher.main(["--data-dir", str(site), "--publish", "--prefix", r2.prefix[:-1], "--public-base", r2.base])
    assert r2.events[-1] == ("HTTPS", POINTER)


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--dry-run", "--publish"],
        ["--publish", "--workers", "0"],
        ["--publish", "--create-only", "--expect-prior-etag", '"abc"'],
        ["--publish", "--expect-prior-etag", "*"],
        ["--publish", "--expect-prior-etag", " "],
        ["--publish", "--public-base", "http://example.org/"],
        ["--publish", "--public-base", "https://example.org/a/../b"],
        ["--publish", "--public-base", "https://example.org/%2E%2e"],
        ["--publish", "--public-base", "https://user:pass@example.org/"],
        ["--publish", "--public-base", "https://example.org/?q=1"],
        ["--publish", "--public-base", "https://example.org/#frag"],
        ["--publish", "--public-base", "https://example.org:bad/"],
        ["--publish", "--bucket", "staging"],
        ["--dry-run", "--prefix", "refspec-explorer/stage"],
        ["--publish", "--bucket", "staging", "--public-base", BASE],
        ["--publish", "--bucket", "staging", "--public-base", "https://DATA.spicygov.ai.:443/%72efspec-explorer"],
        ["--publish", "--prefix", "refspec-explorer/dev", "--public-base", "  " + BASE.rstrip("/") + " "],
        ["--publish", "--prefix", "refspec", "--public-base", "https://example.org/"],
        ["--publish", "--prefix", "ddk-catalogs/refspec", "--public-base", "https://example.org/"],
        ["--publish", "--prefix", "refspec-explorer-other", "--public-base", "https://example.org/"],
    ],
)
def test_invalid_cli_never_publishes(site, flags):
    with pytest.raises(SystemExit) as exc:
        publisher.main(["--data-dir", str(site), *flags])
    assert exc.value.code == 2
