"""Offline publication checks, including the bytes and headers seen by the browser."""

import gzip
import io
import json
from contextlib import closing

import httpx
import publish_r2 as publisher
import pytest
from botocore.exceptions import ClientError
from botocore.httpsession import URLLib3Session

POINTER = "manifest-3.json"
BASE = "https://data.spicygov.ai/refspec-explorer/"
ORIGIN = "https://ref.formspec.org"
LISTS = "v3/lists.bin"
CRITICAL = {LISTS, "v3/ties-12345678.bin", "v3/ideas-abcdef12/graph.bin", "v3/ideas-abcdef12/paths.bin"}
SHARDS = [f"v3/k/{n:02}.bin" for n in range(16)]


@pytest.fixture
def site(tmp_path):
    manifest = {
        "format": 3,
        "version": "v3",
        "ties": "ties-12345678",
        "ideas": {"at": "ideas-abcdef12", "graph": "graph"},
    }
    (tmp_path / POINTER).write_text(json.dumps(manifest, indent=2))
    for rel in CRITICAL.union(SHARDS):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(rel.encode(), mtime=0))
    (tmp_path / "old").mkdir()
    (tmp_path / "old/lists.bin").write_bytes(b"stale")
    return tmp_path


class ShortReads(io.BytesIO):
    def read(self, size=-1):
        assert 0 < size <= 1024 * 1024, "Readback must stream"
        return super().read(min(7, size))


class FakeR2:
    def __init__(self, bucket="spicy-regs", prefix="refspec-explorer"):
        self.bucket = bucket
        self.prefix = prefix + "/"
        self.objects = {}
        self.events = []
        self.bodies = []
        self.corrupt = None

    def record(self, verb, bucket, key):
        assert bucket == self.bucket
        assert key.startswith(self.prefix) and ".." not in key
        rel = key.removeprefix(self.prefix)
        assert rel == POINTER or rel.startswith("v3/")
        self.events.append((verb, rel))
        return rel

    def put_object(self, *, Bucket, Key, Body, ContentType, CacheControl, IfNoneMatch=None):
        # No **kwargs: passing ContentEncoding (even None) fails the call.
        rel = self.record("PUT", Bucket, Key)
        if rel == POINTER:
            assert (ContentType, CacheControl, IfNoneMatch) == ("application/json", "no-cache", None)
        else:
            assert ContentType == "application/octet-stream"
            assert CacheControl == "public, max-age=31536000, immutable"
            assert IfNoneMatch == "*"
            if rel in self.objects:
                raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 412}}, "PutObject")
        self.objects[rel] = Body

    def get_object(self, *, Bucket, Key):
        rel = self.record("GET", Bucket, Key)
        body = ShortReads(self.objects[rel] + (b"!" if rel == self.corrupt else b""))
        self.bodies.append(body)
        return {"Body": body}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected remote access")

    for key in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(URLLib3Session, "send", unexpected)
    monkeypatch.setattr(httpx, "stream", unexpected)


def test_botocore_sends_unwrapped_shards_without_content_encoding(monkeypatch):
    monkeypatch.setenv("R2_ENDPOINT", "https://r2.invalid")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "offline")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "offline")
    data = gzip.compress(b"lists", mtime=0)

    def inspect(self, request):
        assert "Content-Encoding" not in request.headers
        assert request.headers["Content-Type"] == b"application/octet-stream"
        assert request.headers["If-None-Match"] == b"*"
        assert request.body.read() == data
        raise RuntimeError("Stopped before network")

    monkeypatch.setattr(URLLib3Session, "send", inspect)
    with closing(publisher.r2_client()) as client, pytest.raises(RuntimeError, match="Stopped before network"):
        client.put_object(
            Bucket="spicy-regs", Body=data, IfNoneMatch="*", **publisher.put_options("refspec-explorer", LISTS)
        )


def test_publish_from_cli_orders_all_writes_then_readback_then_pointer_then_https(site, monkeypatch):
    r2 = FakeR2()
    for key in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(key, key)

    def client(service, *, endpoint_url, region_name, aws_access_key_id, aws_secret_access_key, config):
        assert (service, endpoint_url, region_name) == ("s3", "R2_ENDPOINT", "auto")
        assert (aws_access_key_id, aws_secret_access_key) == ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
        return r2

    def public(request):
        assert request.method == "GET" and str(request.url).startswith(BASE)
        assert request.headers["Origin"] == ORIGIN and "RefSpec" in request.headers["User-Agent"]
        rel = str(request.url).removeprefix(BASE)
        r2.events.append(("HTTPS", rel))
        return httpx.Response(
            200, headers={"Access-Control-Allow-Origin": "*" if rel == POINTER else ORIGIN}, content=r2.objects[rel]
        )

    monkeypatch.setattr(publisher.boto3, "client", client)
    with httpx.Client(transport=httpx.MockTransport(public)) as web:
        monkeypatch.setattr(httpx, "stream", web.stream)
        publisher.main(["--data-dir", str(site), "--publish"])

    files = CRITICAL.union(SHARDS)
    count = len(files)
    assert set(r2.events[:count]) == {("PUT", rel) for rel in files}
    assert r2.events[count:] == [
        *(("GET", rel) for rel in sorted(CRITICAL.union(SHARDS[::2]))),
        ("PUT", POINTER),
        ("HTTPS", POINTER),
        ("HTTPS", LISTS),
    ]
    assert r2.objects == {rel: (site / rel).read_bytes() for rel in files | {POINTER}}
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
            "https://example.org/test/deploy",
        ]
    )
    out = capsys.readouterr().out
    assert "s3://staging/test/deploy/v3/: 20 immutable files" in out
    assert "Verify 12 files before switching https://example.org/test/deploy/manifest-3.json" in out
    assert "Dry run complete" in out


@pytest.mark.parametrize(
    "bad", [{"ContentEncoding": "gzip"}, {"ContentEncoding": None}, {"ContentType": "application/gzip"}]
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


def test_412_on_an_unsampled_shard_requires_identical_bytes(site):
    r2 = FakeR2(bucket="other", prefix="staging/explorer")
    bundle = publisher.plan(site, "staging/explorer")
    rel = SHARDS[1]
    assert rel not in bundle.readback
    r2.objects[rel] = (site / rel).read_bytes()
    publisher.publish(r2, bundle, r2.bucket, "staging/explorer", 2)
    assert ("GET", rel) in r2.events
    assert r2.events[-1] == ("PUT", POINTER)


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


@pytest.mark.parametrize("rel", sorted(CRITICAL))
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
    ("rel", "status", "headers", "error"),
    [
        (LISTS, 200, {"Access-Control-Allow-Origin": "*", "Content-Encoding": "gzip"}, "Content-Encoding"),
        (LISTS, 200, {}, "Access-Control-Allow-Origin"),
        (POINTER, 200, {}, "Access-Control-Allow-Origin"),
        (POINTER, 200, {"Access-Control-Allow-Origin": "https://wrong.example"}, "Access-Control-Allow-Origin"),
        (LISTS, 404, {}, "HTTP 404"),
        (POINTER, 200, {"Access-Control-Allow-Origin": "*"}, "SHA-256 mismatch"),
    ],
)
def test_bad_public_response_fails_after_pointer_swap(site, monkeypatch, rel, status, headers, error):
    r2 = FakeR2()
    monkeypatch.setattr(publisher, "r2_client", lambda: r2)

    def public(request):
        assert POINTER in r2.objects
        if str(request.url) == BASE + rel:
            return httpx.Response(status, headers=headers, stream=httpx.ByteStream(b"stale"))
        return httpx.Response(200, headers={"Access-Control-Allow-Origin": "*"}, content=r2.objects[POINTER])

    with httpx.Client(transport=httpx.MockTransport(public)) as web:
        monkeypatch.setattr(httpx, "stream", web.stream)
        with pytest.raises(ValueError, match=error):
            publisher.main(["--data-dir", str(site), "--publish"])


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--dry-run", "--publish"],
        ["--publish", "--workers", "0"],
        ["--publish", "--public-base", "http://example.org/"],
    ],
)
def test_invalid_cli_never_publishes(site, flags):
    with pytest.raises(SystemExit) as exc:
        publisher.main(["--data-dir", str(site), *flags])
    assert exc.value.code == 2
