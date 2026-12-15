# PyInstaller spec — builds a single-file `opendive` executable per OS.
#
#   pip install pyinstaller
#   pyinstaller --noconfirm --clean packaging/opendive.spec
#
# CI builds this on v* tags (.github/workflows/release.yml) and attaches
# opendive-<os>-<arch> to the GitHub release. The spec is intentionally
# simple: the whole package + its assets, Tk bundled because the windowed
# app needs it.
import os
import sys

# PyInstaller defines SPECPATH; fall back to cwd for older versions.
ROOT = os.path.abspath(os.path.join(globals().get("SPECPATH", os.getcwd()), ".."))
sys.path.insert(0, ROOT)

datas = [
    (os.path.join(ROOT, "opendive", "assets"), os.path.join("opendive", "assets")),
    (os.path.join(ROOT, "opendive", "web"), os.path.join("opendive", "web")),
]

a = Analysis(
    [os.path.join(ROOT, "packaging", "entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "opendive.app",
        "opendive.session",
        "opendive.voice",
        "opendive.install",
        "opendive.desktop_entry",
        "opendive.mcp_server",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "numpy", "torch", "faster_whisper", "sounddevice", "langchain_core"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="opendive",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
