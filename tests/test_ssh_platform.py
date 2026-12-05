"""Portable checks that SSH profile loading fails closed without no-follow opens."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from antness.hardware.transports.ssh import _read_profile_file


def test_profile_file_loading_refuses_hosts_without_no_follow_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("board.example ssh-ed25519 AAAAfixture\n", encoding="ascii")

    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)

    with pytest.raises(ValueError, match="no-follow opens"):
        _read_profile_file(known_hosts, private=False, max_bytes=2048)
