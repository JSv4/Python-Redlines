"""Resolving an already-extracted binary must not require write access to it or its archive."""
import os
import sys

import pytest

from python_redlines import BaseEngine, EngineNotInstalledError
from python_redlines.engines import _detect_rid

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


@pytest.fixture
def engine_class(tmp_path, monkeypatch):
    package = tmp_path / "site" / "fake_engine_binaries"
    (package / "_binaries").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "_binaries" / f"{_detect_rid()}.tar.gz").write_bytes(b"")
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    # Each test builds its own package, so drop the one an earlier test imported.
    monkeypatch.delitem(sys.modules, "fake_engine_binaries", raising=False)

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


def _remove_archive(tmp_path):
    (tmp_path / "site" / "fake_engine_binaries" / "_binaries" / f"{_detect_rid()}.tar.gz").unlink()


def test_extracted_binary_does_not_need_the_archive(engine_class, tmp_path):
    binary = _extracted_binary(tmp_path / "cache", 0o755)
    _remove_archive(tmp_path)

    engine = engine_class(target_path=str(tmp_path / "cache"))

    assert engine.extracted_binaries_path == str(binary)


def test_missing_archive_is_reported_when_nothing_is_extracted(engine_class, tmp_path):
    _remove_archive(tmp_path)

    with pytest.raises(EngineNotInstalledError, match="no binary for platform"):
        engine_class(target_path=str(tmp_path / "cache"))
