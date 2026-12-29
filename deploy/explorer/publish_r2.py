"""Validate an Explorer build or publish its versioned files before switching the manifest."""

import argparse
import gzip
import json
import os
import re
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from hashlib import file_digest, sha256
from itertools import islice
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import ClientError

PUBLIC_BASE = "https://data.spicygov.ai/refspec-explorer/"
ORIGIN = "https://ref.formspec.org"
MANIFEST = re.compile(r"manifest-([0-9]+)\.json")
IMMUTABLE = "public, max-age=31536000, immutable"
CHUNK = 256 * 1024


def r2_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT"],
        region_name="auto",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        # Otherwise botocore wraps HTTPS uploads with Content-Encoding: aws-chunked.
        config=Config(request_checksum_calculation="when_required"),
    )


def safe_part(part):
    if not isinstance(part, str) or ".." in part or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part):
        raise ValueError(f"Unsafe Explorer path component: {part!r}")
    return part


def object_key(prefix, rel_path):
    # Validate before joining. Neither a leading slash nor an empty segment may change the destination.
    for part in (*prefix.split("/"), *rel_path.split("/")):
        safe_part(part)
    return f"{prefix}/{rel_path}"


def object_headers(rel_path):
    if MANIFEST.fullmatch(rel_path):
        return {"ContentType": "application/json", "CacheControl": "no-cache"}
    # data.ts passes the compressed bytes to DecompressionStream itself.
    return {"ContentType": "application/octet-stream", "CacheControl": IMMUTABLE}


def put_options(prefix, rel_path):
    headers = object_headers(rel_path)
    if rel_path.endswith(".bin") and (
        "ContentEncoding" in headers or headers.get("ContentType") != "application/octet-stream"
    ):
        raise ValueError(f"{rel_path} must be application/octet-stream without ContentEncoding")
    return {**headers, "Key": object_key(prefix, rel_path)}


@dataclass(frozen=True)
class Bundle:
    root: Path
    pointer: str
    manifest: bytes
    version: str
    digests: dict[str, bytes]
    readback: list[str]


def critical_files(manifest, version):
    required = {f"{version}/lists.bin"}
    if "ties" in manifest:
        required.add(f"{version}/{safe_part(manifest['ties'])}.bin")
    if "ideas" in manifest:
        ideas = manifest["ideas"]
        if not isinstance(ideas, dict):
            raise ValueError("Invalid ideas in manifest")
        folder = f"{version}/{safe_part(ideas.get('at'))}"
        required.add(f"{folder}/paths.bin")
        if "graph" in ideas:
            required.add(f"{folder}/{safe_part(ideas['graph'])}.bin")
    return required


def version_files(folder):
    # Path.rglob can silently skip unreadable directories. Never publish a partial tree.
    def fail(error):
        raise error

    for parent, _, names in folder.walk(on_error=fail):
        for name in names:
            yield parent / name


def local_digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file: {path}")
    with path.open("rb") as stream:
        if path.suffix == ".bin":
            # Check through the gzip trailer, including its CRC, without retaining the inflated data.
            if not stream.peek(1):
                raise ValueError(f"Empty shard: {path}")
            try:
                with gzip.GzipFile(fileobj=stream, mode="rb") as compressed:
                    while compressed.read(CHUNK):
                        pass
            except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
                raise ValueError(f"Invalid gzip shard: {path}") from exc
            stream.seek(0)
        return file_digest(stream, "sha256").digest()


def plan(root, prefix):
    pointers = list(root.glob("manifest-*.json"))
    if len(pointers) != 1:
        raise ValueError(f"Expected exactly one regular manifest-<N>.json in {root}")
    pointer = pointers[0]
    match = MANIFEST.fullmatch(pointer.name)
    if not match or pointer.is_symlink() or not pointer.is_file():
        raise ValueError(f"Expected a regular manifest-<N>.json: {pointer}")
    put_options(prefix, pointer.name)
    raw = pointer.read_bytes()
    manifest = json.loads(raw)
    number = int(match[1])
    if not isinstance(manifest, dict) or manifest.get("format", number) != number:
        raise ValueError(f"Manifest format disagrees with {pointer.name}")
    version = safe_part(manifest.get("version"))
    folder = root / version
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Expected a version directory: {folder}")

    required = critical_files(manifest, version)
    digests = {}
    for path in version_files(folder):
        rel = path.relative_to(root).as_posix()
        put_options(prefix, rel)
        digests[rel] = local_digest(path)
        if re.fullmatch(r"ties-[^/]+\.bin|ideas-[^/]+/(graph|paths)\.bin", path.relative_to(folder).as_posix()):
            required.add(rel)
    if missing := required.difference(digests):
        raise ValueError(f"Missing Explorer data: {sorted(missing)}")
    # Spread up to eight additional checks across the sorted shard names.
    others = sorted(digests.keys() - required)
    count = min(8, len(others))
    sample = {others[i * len(others) // count] for i in range(count)}
    return Bundle(root, pointer.name, raw, version, digests, sorted(required | sample))


def verify_bytes(key, chunks, expected):
    digest = sha256()
    for chunk in chunks:
        digest.update(chunk)
    if digest.digest() != expected:
        raise ValueError(f"SHA-256 mismatch for {key}")


def verify_r2(client, bucket, key, expected):
    response = client.get_object(Bucket=bucket, Key=key)
    with closing(response["Body"]) as body:
        if key.endswith(".bin") and response.get("ContentEncoding"):
            raise ValueError(f"Unexpected ContentEncoding on {key}")
        verify_bytes(key, iter(lambda: body.read(CHUNK), b""), expected)


def publish(client, bundle, bucket, prefix, workers):
    def upload(rel):
        options = put_options(prefix, rel)
        data = (bundle.root / rel).read_bytes()
        if sha256(data).digest() != bundle.digests[rel]:
            raise ValueError(f"File changed after validation: {rel}")
        try:
            client.put_object(Bucket=bucket, Body=data, IfNoneMatch="*", **options)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            verify_r2(client, bucket, options["Key"], bundle.digests[rel])

    # Bound queued work too. On failure only the in-flight uploads can still complete.
    remaining = iter(bundle.digests)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(upload, rel) for rel in islice(remaining, workers)}
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
            pending.update(pool.submit(upload, rel) for rel in islice(remaining, len(done)))

    for rel in bundle.readback:
        verify_r2(client, bucket, object_key(prefix, rel), bundle.digests[rel])
    client.put_object(Bucket=bucket, Body=bundle.manifest, **put_options(prefix, bundle.pointer))


def verify_public(base, bundle):
    headers = {"Origin": ORIGIN, "User-Agent": "RefSpec-Explorer-Publisher/1.0", "Cache-Control": "no-cache"}
    lists = f"{bundle.version}/lists.bin"
    for rel, expected in ((bundle.pointer, sha256(bundle.manifest).digest()), (lists, bundle.digests[lists])):
        url = base + rel
        with httpx.stream("GET", url, headers=headers, timeout=30) as response:
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code} for {url}")
            if response.headers.get("Access-Control-Allow-Origin") not in ("*", ORIGIN):
                raise ValueError(f"Missing or incompatible Access-Control-Allow-Origin on {url}")
            if rel.endswith(".bin") and "Content-Encoding" in response.headers:
                raise ValueError(f"Unexpected Content-Encoding on {url}")
            verify_bytes(url, response.iter_bytes(), expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--bucket", default="spicy-regs")
    parser.add_argument("--prefix", default="refspec-explorer")
    parser.add_argument("--public-base", default=PUBLIC_BASE)
    parser.add_argument("--workers", type=int, default=8)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--publish", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.workers <= 32:
        parser.error("--workers must be between 1 and 32")
    base = httpx.URL(args.public_base)
    if base.scheme != "https" or not base.host or base.query or base.fragment or base.userinfo:
        parser.error("--public-base must be an HTTPS directory URL")
    public = str(base).rstrip("/") + "/"
    bundle = plan(args.data_dir, args.prefix)
    print(f"s3://{args.bucket}/{args.prefix}/{bundle.version}/: {len(bundle.digests)} immutable files")
    print(f"Verify {len(bundle.readback)} files before switching {public}{bundle.pointer}", flush=True)
    if args.dry_run:
        print("Dry run complete. No remote requests made.")
        return
    publish(r2_client(), bundle, args.bucket, args.prefix, args.workers)
    print(f"Switched {bundle.pointer}. Checking public responses.", flush=True)
    verify_public(public, bundle)
    print("Verified public manifest and lists.bin.")


if __name__ == "__main__":
    main()
