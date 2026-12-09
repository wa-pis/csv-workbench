# PyInstaller supplies build targets and SPECPATH when executing this spec.
# ruff: noqa: F821
from pathlib import Path

from csv_workbench import __version__

a = Analysis(
    [str(Path(SPECPATH).parent / "src/csv_workbench/main.py")],
    hiddenimports=["uuid"],
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="csv-workbench",
    console=False,
    upx=True,
)
coll = COLLECT(exe, a.binaries, a.datas, name="csv-workbench", upx=True)
app = BUNDLE(
    coll,
    name="csv-workbench.app",
    version=__version__,
    info_plist={"CFBundleVersion": __version__},
)
