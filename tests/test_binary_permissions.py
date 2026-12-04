"""Resolving an already-extracted binary must not require write access to it."""
import os
import sys

import pytest

from python_redlines import BaseEngine
from python_redlines.engines import _detect_rid

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


@pytest.fixture
def engine_class(tmp_path, monkeypatch):
    package = tmp_path / "site" / "fake_engine_binaries"
    (package / "_binaries").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "_binaries" / f"{_detect_rid()}.tar.gz").write_bytes(b"")
    monkeypatch.syspath_prepend(str(tmp_path / "site"))

    class FakeEngine(BaseEngine):
        BINARY_PACKAGE = "fake_engine_binaries"
        BINARY_BASE_NAME = "fake-engine"
        EXTRA_NAME = "fake"

    return FakeEngine


def _extracted_binary(target, mode):
    binary = target / _detect_rid() / "fake-engine"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n")
    binary.chmod(mode)
    return binary


def test_executable_binary_is_not_chmodded(engine_class, tmp_path, monkeypatch):
    binary = _extracted_binary(tmp_path / "cache", 0o755)

    def refuse(path, mode):
        raise PermissionError(1, "Operation not permitted", str(path))

    monkeypatch.setattr(os, "chmod", refuse)

    engine = engine_class(target_path=str(tmp_path / "cache"))

    assert engine.extracted_binaries_path == str(binary)


def test_non_executable_binary_is_made_executable(engine_class, tmp_path):
    binary = _extracted_binary(tmp_path / "cache", 0o644)

    engine_class(target_path=str(tmp_path / "cache"))

    assert os.access(binary, os.X_OK)
