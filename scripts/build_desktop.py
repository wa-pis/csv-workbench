"""Build and smoke-test a standalone bundle on the current OS."""

import os
import platform
import plistlib
import subprocess
import sys
import tarfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PyInstaller.__main__ import run

from csv_workbench import __version__


def verify_macos_bundle(bundle):
    info = plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes())
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        if info.get(key) != __version__:
            raise RuntimeError(f"{key} must be {__version__!r}, got {info.get(key)!r}")
    subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", str(bundle.resolve())],
        check=True, timeout=60,
    )
    print(f"Verified macOS bundle version {__version__} and code signature")


def main():
    os.chdir(Path(__file__).resolve().parents[1])
    name = "csv-workbench"
    if sys.platform == "darwin":
        run(["--noconfirm", "scripts/csv-workbench-macos.spec"])
    else:
        run(
            [
                "--noconfirm",
                "--onedir",
                "--windowed",
                "--hidden-import=uuid",
                "--name",
                name,
                "src/csv_workbench/main.py",
            ]
        )
    bundle = Path("dist") / name
    executable = bundle / name
    if sys.platform == "darwin":
        bundle = bundle.with_suffix(".app")
        executable = bundle / "Contents" / "MacOS" / name
        verify_macos_bundle(bundle)
    elif sys.platform == "win32":
        executable = executable.with_suffix(".exe")
    subprocess.run([str(executable.resolve()), "--smoke-test"], check=True, timeout=60)

    if sys.platform == "darwin":
        # Exercise the bundled Cocoa plugin; offscreen smoke tests cannot catch QTBUG-149612.
        subprocess.run([str(executable.resolve()), "--accessibility-smoke-test"],
                       check=True, timeout=60)

    archive = bundle.parent / f"{name}-{platform.system()}-{platform.machine()}.zip"
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(bundle), str(archive)], check=True)
    elif sys.platform.startswith("linux"):
        with tarfile.open(archive.with_suffix(".tar.gz"), "w:gz") as output:
            output.add(bundle, arcname=bundle.name)
    else:
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
            for path in bundle.rglob("*"):
                if path.is_file():
                    output.write(path, path.relative_to(bundle.parent))


if __name__ == "__main__":
    main()
