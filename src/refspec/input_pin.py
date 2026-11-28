"""Small, transformation-free helpers for authenticating pinned input bytes.

Readers refuse missing or non-regular files, open without following symlinks,
and check the same descriptor around the read. They raise ``ValueError`` for
unsafe inputs or pin mismatches, before any parsing takes place.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from contextlib import contextmanager, nullcontext
from os import stat_result
from pathlib import Path

_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


def _validate_expected_sha256(label: str, expected_sha256: str) -> None:
    if _SHA256.fullmatch(expected_sha256) is None:
        raise ValueError(f"invalid expected SHA-256 for {label}: {expected_sha256!r}")


def _validate_expected_pin(label: str, expected_sha256: str, expected_byte_length: int) -> None:
    _validate_expected_sha256(label, expected_sha256)
    if (
        not isinstance(expected_byte_length, int)
        or isinstance(expected_byte_length, bool)
        or expected_byte_length < 0
    ):
        raise ValueError(f"invalid expected byte length for {label}: {expected_byte_length}")


def _snapshot_identity(metadata: stat_result) -> tuple[int, int, int, int]:
    """Return the device/inode/size/mtime tuple compared across a pinned read."""

    return metadata.st_dev, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns


@contextmanager
def _open_regular_snapshot(path: Path, label: str):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError(f"pinned input is missing or unsafe: {label}")
            stream = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
    except OSError as error:
        raise ValueError(f"pinned input is missing or unsafe: {label}") from error
    with stream:
        yield stream
        if _snapshot_identity(before) != _snapshot_identity(os.fstat(stream.fileno())):
            raise ValueError(f"pinned input changed while it was read: {label}")


def snapshot_regular_file(
    source: Path, target: Path | None, *, expected_sha256: str | None = None, logical_path: str,
) -> tuple[str, int, tuple[int, int]]:
    """Hash one regular-file read, optionally copying those exact bytes to a new private file.

    Return the digest, byte count, and (device, inode) from the verified descriptor.
    Supply the external digest for trusted inputs. Omit it only when measuring
    the identity of an untrusted candidate. Callers own the staging directory.
    """

    if expected_sha256 is not None:
        _validate_expected_sha256(logical_path, expected_sha256)
    digest = hashlib.sha256()
    size = 0
    with _open_regular_snapshot(source, logical_path) as stream, (
        target.open("xb") if target is not None else nullcontext()
    ) as sink:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
            if sink is not None:
                sink.write(block)
        metadata = os.fstat(stream.fileno())
    observed = "sha256:" + digest.hexdigest()
    if expected_sha256 is not None and observed != expected_sha256:
        raise ValueError(f"input pin differs for {logical_path}: expected {expected_sha256}, observed {observed}")
    return observed, size, (metadata.st_dev, metadata.st_ino)


def _verify_observed_pin(
    label: str,
    expected_sha256: str,
    expected_byte_length: int,
    observed_sha256: str,
    observed_byte_length: int,
) -> None:
    if observed_sha256 != expected_sha256 or observed_byte_length != expected_byte_length:
        raise ValueError(
            f"pinned input differs (input pin differs) for {label}: "
            f"expected=({expected_byte_length}, {expected_sha256}), "
            f"observed=({observed_byte_length}, {observed_sha256})"
        )


def verify_file_pin(
    path: Path,
    *,
    expected_sha256: str,
    expected_byte_length: int,
    logical_path: str | None = None,
) -> tuple[str, int]:
    """Verify one regular file without interpreting or transforming its contents."""

    label = logical_path or path.as_posix()
    _validate_expected_pin(label, expected_sha256, expected_byte_length)
    observed_sha256, observed_byte_length, _ = snapshot_regular_file(path, None, logical_path=label)
    _verify_observed_pin(
        label,
        expected_sha256,
        expected_byte_length,
        observed_sha256,
        observed_byte_length,
    )
    return observed_sha256, observed_byte_length


def read_verified_file_pin(
    path: Path,
    *,
    expected_sha256: str,
    expected_byte_length: int,
    logical_path: str | None = None,
) -> bytes:
    """Read and authenticate one immutable byte snapshot for immediate parsing."""

    label = logical_path or path.as_posix()
    _validate_expected_pin(label, expected_sha256, expected_byte_length)
    with _open_regular_snapshot(path, label) as stream:
        payload = stream.read(expected_byte_length + 1)

    observed_sha256 = "sha256:" + hashlib.sha256(payload).hexdigest()
    observed_byte_length = len(payload)
    _verify_observed_pin(
        label,
        expected_sha256,
        expected_byte_length,
        observed_sha256,
        observed_byte_length,
    )
    return payload
