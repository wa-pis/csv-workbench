import importlib.util
import plistlib
import runpy
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

import csv_workbench

pytest.importorskip("PyInstaller", reason="Desktop packaging requires the build extra")

ROOT = Path(__file__).resolve().parents[1]
MAC_SPEC = ROOT / "scripts/csv-workbench-macos.spec"


@pytest.fixture
def packaging(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("desktop_packaging", ROOT / "scripts/build_desktop.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/build_desktop.py"))
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(module, "platform", SimpleNamespace(system=lambda: "Darwin", machine=lambda: "arm64"))
    monkeypatch.setattr(module, "verify_re2_macos_binaries", lambda paths: None)
    return module


def write_plist(tmp_path, info):
    bundle = tmp_path / "dist/csv-workbench.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    return bundle


def test_macos_spec_uses_project_version_before_signing_and_smoke(packaging, monkeypatch, tmp_path):
    monkeypatch.setattr(csv_workbench, "__version__", "0.2.0")
    monkeypatch.setattr(packaging, "__version__", "0.2.0")
    calls = []
    plist_bytes = []

    def analysis(scripts, **kwargs):
        assert scripts == [str(ROOT / "src/csv_workbench/main.py")]
        assert kwargs["hiddenimports"] == ["uuid"]
        return SimpleNamespace(pure=[], scripts=[], binaries=[], datas=[])

    def bundle(*args, **kwargs):
        assert kwargs["name"] == "csv-workbench.app"
        assert "bundle_identifier" not in kwargs
        info = {"CFBundleShortVersionString": kwargs["version"], **kwargs["info_plist"]}
        path = write_plist(tmp_path, info)
        plist_bytes.append((path / "Contents/Info.plist").read_bytes())
        calls.append("bundle")

    def executable(*args, **kwargs):
        assert kwargs["exclude_binaries"] is True
        assert kwargs["console"] is False
        assert kwargs["name"] == "csv-workbench"

    def build(args):
        assert args == ["--noconfirm", "scripts/csv-workbench-macos.spec"]
        runpy.run_path(str(MAC_SPEC), init_globals={
            "SPECPATH": str(MAC_SPEC.parent),
            "Analysis": analysis,
            "PYZ": lambda *args: None,
            "EXE": executable,
            "COLLECT": lambda *args, **kwargs: None,
            "BUNDLE": bundle,
        })

    def command(args, **kwargs):
        assert kwargs["check"] is True
        calls.append(args[0] if args[0] in {"codesign", "ditto"} else args[1])

    monkeypatch.setattr(packaging, "run", build)
    monkeypatch.setattr(packaging, "subprocess", SimpleNamespace(run=command))
    packaging.main()
    assert calls == ["bundle", "codesign", "--smoke-test", "--accessibility-smoke-test", "ditto"]
    path = tmp_path / "dist/csv-workbench.app/Contents/Info.plist"
    assert path.read_bytes() == plist_bytes[0]
    assert plistlib.loads(path.read_bytes()) == {
        "CFBundleShortVersionString": "0.2.0", "CFBundleVersion": "0.2.0",
    }


@pytest.mark.parametrize("key", ["CFBundleShortVersionString", "CFBundleVersion"])
@pytest.mark.parametrize("missing", [False, True])
def test_macos_bundle_rejects_missing_or_wrong_version(packaging, tmp_path, key, missing):
    info = {"CFBundleShortVersionString": packaging.__version__, "CFBundleVersion": packaging.__version__}
    if missing:
        del info[key]
    else:
        info[key] = "0.0.0"
    bundle = write_plist(tmp_path, info)
    packaging.subprocess = SimpleNamespace(run=lambda *args, **kwargs: pytest.fail("must reject before codesign"))
    with pytest.raises(RuntimeError, match=key):
        packaging.verify_macos_bundle(bundle)


def test_invalid_signature_stops_before_smoke_or_archive(packaging, monkeypatch, tmp_path):
    write_plist(tmp_path, {
        "CFBundleShortVersionString": packaging.__version__, "CFBundleVersion": packaging.__version__,
    })
    monkeypatch.setattr(packaging, "run", lambda args: None)
    calls = []

    def command(args, **kwargs):
        calls.append(args)
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(packaging, "subprocess", SimpleNamespace(run=command))
    with pytest.raises(subprocess.CalledProcessError):
        packaging.main()
    assert len(calls) == 1
    assert calls[0][:4] == ["codesign", "--verify", "--deep", "--strict"]
    assert not list((tmp_path / "dist").glob("*.zip"))


@pytest.mark.parametrize("platform,system", [("win32", "Windows"), ("linux", "Linux")])
def test_non_macos_keeps_cli_build_smoke_and_archive(packaging, monkeypatch, tmp_path, platform, system):
    monkeypatch.setattr(packaging, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(packaging, "platform", SimpleNamespace(system=lambda: system, machine=lambda: "x86_64"))
    bundle = tmp_path / "dist/csv-workbench"
    bundle.mkdir(parents=True)
    (bundle / "payload").write_bytes(b"complete bundle")
    builds = []
    commands = []
    monkeypatch.setattr(packaging, "run", builds.append)
    monkeypatch.setattr(packaging, "subprocess", SimpleNamespace(run=lambda args, **kwargs: commands.append(args)))
    packaging.main()
    assert builds == [[
        "--noconfirm", "--onedir", "--windowed", "--hidden-import=uuid", "--name",
        "csv-workbench", "src/csv_workbench/main.py",
    ]]
    assert len(commands) == 1 and commands[0][1] == "--smoke-test"
    if platform == "win32":
        assert commands[0][0].endswith("csv-workbench.exe")
        with ZipFile(tmp_path / "dist/csv-workbench-Windows-x86_64.zip") as archive:
            assert archive.read("csv-workbench/payload") == b"complete bundle"
    else:
        with tarfile.open(tmp_path / "dist/csv-workbench-Linux-x86_64.tar.gz") as archive:
            assert archive.extractfile("csv-workbench/payload").read() == b"complete bundle"
