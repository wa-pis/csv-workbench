import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyInstaller", reason="Desktop packaging requires the build extra")


@pytest.fixture
def packaging():
    path = Path(__file__).resolve().parents[1] / "scripts/build_desktop.py"
    spec = importlib.util.spec_from_file_location("search_packaging", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("architecture", ["arm64", "x86_64"])
@pytest.mark.parametrize("minimum", ["13.0", "14.0"])
def test_re2_binary_allows_supported_macos_wheels(packaging, monkeypatch, tmp_path, architecture, minimum):
    binary = tmp_path / "_re2.so"
    calls = []

    def run(command, **kwargs):
        assert kwargs == {"check": True, "timeout": 15, "capture_output": True, "text": True}
        calls.append(command)
        return SimpleNamespace(stdout=architecture if command[0] == "lipo" else f"    minos {minimum}\n")

    monkeypatch.setattr(packaging.platform, "machine", lambda: architecture)
    monkeypatch.setattr(packaging.subprocess, "run", run)
    packaging.verify_re2_macos_binaries([binary, binary])
    assert calls == [["lipo", "-archs", str(binary)], ["vtool", "-show-build", str(binary)]]


@pytest.mark.parametrize("architectures,metadata,error", [
    ("arm64", "minos 15.0", "newer than 14.0"),
    ("arm64", "minos 14.0.1", "newer than 14.0"),
    ("arm64", "sdk 26.0", "minimum OS metadata"),
    ("x86_64", "minos 14.0", "architecture"),
])
def test_incompatible_or_unverifiable_re2_binary_stops_packaging(
    packaging, monkeypatch, tmp_path, architectures, metadata, error,
):
    monkeypatch.setattr(packaging.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(packaging.subprocess, "run", lambda command, **kwargs: SimpleNamespace(
        stdout=architectures if command[0] == "lipo" else metadata,
    ))
    with pytest.raises(RuntimeError, match=error):
        packaging.verify_re2_macos_binaries([tmp_path / "_re2.so"])


def test_missing_native_extension_stops_packaging(packaging):
    with pytest.raises(RuntimeError, match="missing"):
        packaging.verify_re2_macos_binaries([])


def test_installed_binary_is_located_without_importing_the_native_engine(packaging, monkeypatch, tmp_path):
    files = [Path("re2/_re2.cpython-312-darwin.so"), Path("re2/__init__.py"), Path("other/_re2.so")]
    monkeypatch.setattr(packaging, "distribution", lambda name: SimpleNamespace(
        files=files, locate_file=lambda path: tmp_path / path,
    ))
    assert packaging.installed_re2_binaries() == [tmp_path / files[0]]
