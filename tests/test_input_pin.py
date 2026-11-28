"""Pinned inputs must release the descriptor even when validation refuses it."""

import errno
import os

import pytest

from refspec.input_pin import snapshot_regular_file


def test_directory_rejection_closes_descriptor(tmp_path, monkeypatch):
    opened = []
    real_open = os.open

    def track_open(path, flags):
        fd = real_open(path, flags)
        opened.append(fd)
        return fd

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", track_open)
        with pytest.raises(ValueError, match="pinned input is missing or unsafe"):
            snapshot_regular_file(tmp_path, None, logical_path="directory")

    (fd,) = opened
    try:
        os.fstat(fd)
    except OSError as error:
        assert error.errno == errno.EBADF
    else:
        os.close(fd)
        pytest.fail("directory descriptor remained open after rejection")
