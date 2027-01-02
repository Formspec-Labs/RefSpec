"""Rehearse or publish the checked catalog. Only this catalog's R2 prefix is writable."""

import argparse
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from catalog import PREFIX, build
from ddk import publication as dp
from ddk.catalog_access import CatalogError
from sources import AGENT


class R2:
    def __init__(self):
        self.client = boto3.client(
            "s3",
            endpoint_url=os.environ["R2_ENDPOINT"],
            region_name="auto",
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        )

    @staticmethod
    def request(operation, key, **options):
        try:
            return operation(Bucket="spicy-regs", Key=key, **options)
        except ClientError as exc:
            status = exc.response["ResponseMetadata"]["HTTPStatusCode"]
            if status in (404, 412):
                code = "CATALOG-OBJECT-MISSING" if status == 404 else "CATALOG-REMOTE-CONFLICT"
                raise CatalogError(code, f"HTTP {status} on {key}") from exc
            raise

    def head_object(self, key):
        obj = self.request(self.client.head_object, key)
        return {"size": obj["ContentLength"], "etag": obj["ETag"].strip('"'), "contentType": obj["ContentType"]}

    def get_bytes(self, key, *, byte_range=None, if_match=None):
        options = {}
        if byte_range:
            options["Range"] = f"bytes={byte_range[0]}-{byte_range[1]}"
        if if_match:
            options["IfMatch"] = if_match
        response = self.request(self.client.get_object, key, **options)
        with response["Body"] as stream:
            return stream.read()

    def put_bytes(self, key, data, *, content_type, if_none_match=False, if_match=None):
        pointer = key == f"{PREFIX}/current.json"
        if not key.startswith(f"{PREFIX}/") or ".." in key.split("/") or (not pointer and not if_none_match):
            raise ValueError(f"Refuse write outside immutable RefSpec catalog objects: {key}")
        if bool(if_match) == bool(if_none_match):
            raise ValueError("Require exactly one pointer or create-only precondition")
        result = self.request(
            self.client.put_object,
            key,
            Body=data,
            ContentType=content_type,
            CacheControl="no-store" if pointer else "public, max-age=31536000, immutable",
            **({"IfNoneMatch": "*"} if if_none_match else {"IfMatch": if_match}),
        )
        return {"etag": result["ETag"].strip('"')}


def stage_data(storage, paths):
    for key, path in paths.items():
        if not key.startswith(f"{PREFIX}/data/"):
            continue
        data = path.read_bytes()
        if key != f"{PREFIX}/data/{sha256(data).hexdigest()}/{path.name}":
            raise ValueError(f"Changed table: {path.name}")
        try:
            storage.put_bytes(key, data, content_type="application/vnd.apache.parquet", if_none_match=True)
        except CatalogError as exc:
            if exc.code != "CATALOG-REMOTE-CONFLICT" or data != storage.get_bytes(key):
                raise


def publication_summary(receipt):
    """Keep the evidence and the artifact list. The full catalog already has its own files."""
    readback = receipt["readback"]
    return {
        "status": receipt["status"],
        "release_id": readback["release_id"],
        "lock_sha256": readback["lock_sha256"],
        "etag": readback["etag"],
        "catalog_artifacts": sorted(readback["catalog_artifacts"]),
        "parquet_referenced": receipt["parquet_referenced"],
    }


def _write_json_atomic(path: Path, payload: dict) -> None:
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload) + "\n")
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prior", type=Path, help="Saved current.json for the release being replaced.")
    parser.add_argument("--prior-etag", help="ETag of the saved pointer, required with --prior.")
    parser.add_argument("--publish", metavar="REHEARSED_LOCK_SHA256")
    parser.add_argument("--json-out", type=Path, help="Write the final JSON summary object to this file.")
    args = parser.parse_args(argv)
    if bool(args.prior) != bool(args.prior_etag):
        parser.error("--prior and --prior-etag must be supplied together")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    previous = args.prior.read_bytes() if args.prior else None
    prior = json.loads(previous)["release_id"] if previous else None
    expected = (
        dp.ExpectedPointer.present(args.prior_etag, sha256(previous).hexdigest(), len(previous))
        if previous
        else dp.ExpectedPointer.absent()
    )
    with redirect_stdout(sys.stderr):
        bundle, paths = build(args.cache.resolve(), out, prior, expected)
        dry = dp.dry_run_remote_publication(
            bundle.plan,
            destination=bundle.destination,
            member_paths=paths,
            user_agent=AGENT,
            live_pointer_bytes=previous,
            live_pointer_etag=args.prior_etag,
            expected_prior_release_id=prior,
            receipt_out_dir=out / "dry",
        )
    summary = {"release": bundle.release_id, "lock": bundle.lock_sha256, "rehearsal": dry["status"]}
    print(json.dumps(summary), flush=True)
    if args.publish is not None:
        if args.publish != bundle.lock_sha256 or dry["status"] != "dry_run_accepted":
            raise ValueError("Publish the exact rehearsed release only")
        with redirect_stdout(sys.stderr):
            store = R2()
            stage_data(store, paths)
            receipt = dp.publish_and_verify_remote_publication(
                bundle,
                storage=store,
                user_agent=AGENT,
                verify_member_bytes=True,
                receipt_out_dir=out / "published",
            )
        (out / "publication.json").write_text(json.dumps(publication_summary(receipt), indent=2) + "\n")
        summary = {"release": bundle.release_id, "publication": receipt["status"]}
        print(json.dumps(summary), flush=True)
    if args.json_out:
        _write_json_atomic(args.json_out, summary)


if __name__ == "__main__":
    main()
