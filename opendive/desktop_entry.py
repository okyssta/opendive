"""Desktop integration — make OpenDive a first-class app in the launcher/dock.

`install()` writes:
  ~/.local/share/applications/opendive.desktop        (main window)
  ~/.local/share/applications/opendive-dock.desktop   (floating dock pill)
  ~/.local/share/icons/hicolor/<size>/apps/opendive.png
and refreshes the desktop database when the tools exist. No root needed;
`uninstall()` removes exactly those files.

WM_CLASS is `OpenDive` (set by TkApp), matching StartupWMClass so the
window groups under the launcher entry and shows the icon in docks.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .icon import SIZES, icon_path, write_icons

APP_ID = "opendive"

MAIN_DESKTOP = """[Desktop Entry]
Type=Application
Version=1.0
Name=OpenDive
GenericName=Computer-use agent
Comment=Skydive-style computer-use agent — talk or type, it drives your desktop in real time
Exec={exec_main}
Icon={icon}
Terminal=false
Categories=Utility;Accessibility;Office;
Keywords=agent;computer-use;automation;voice;ai;skydive;mcp;
StartupNotify=true
StartupWMClass=OpenDive
Actions=dock;

[Desktop Action dock]
Name=Open floating dock
Exec={exec_dock}
Icon={icon}
"""

DOCK_DESKTOP = """[Desktop Entry]
Type=Application
Version=1.0
Name=OpenDive Dock
Comment=OpenDive floating status dock — talk, stop, open
Exec={exec_dock}
Icon={icon}
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
StartupWMClass=OpenDiveDock
"""


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))


def _bin(name: str) -> str:
    """Prefer the console script on PATH; fall back to `python -m`."""
    found = shutil.which(name)
    if found:
        return found
    return f"{'python3'} -m opendive.cli"


def desktop_entries(exec_main: str | None = None, exec_dock: str | None = None,
                    icon: str | None = None) -> dict[str, str]:
    """The .desktop file contents (pure; used by tests without writing)."""
    exe = shutil.which("opendive")
    exec_main = exec_main or (f"{exe} app" if exe else "opendive app")
    exec_dock = exec_dock or (f"{exe} dock" if exe else "opendive dock")
    icon = icon or str(icon_path(256) or "")
    return {
        MAIN_DESKTOP: MAIN_DESKTOP.format(exec_main=exec_main, exec_dock=exec_dock, icon=icon),
        "dock": DOCK_DESKTOP.format(exec_dock=exec_dock, icon=icon),
    }


def install(prefix: Path | None = None, exec_main: str | None = None,
            exec_dock: str | None = None, write_icon_files: bool = True) -> dict:
    """Install launcher entries + icons. Returns {ok, files, refreshed}."""
    data = Path(prefix) if prefix else _data_home()
    apps = data / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    entries = desktop_entries(exec_main=exec_main, exec_dock=exec_dock)

    main_path = apps / f"{APP_ID}.desktop"
    dock_path = apps / f"{APP_ID}-dock.desktop"
    main_path.write_text(entries[MAIN_DESKTOP], encoding="utf-8")
    dock_path.write_text(entries["dock"], encoding="utf-8")
    for p in (main_path, dock_path):
        try:
            os.chmod(p, 0o755)
        except OSError:
            pass

    files = [str(main_path), str(dock_path)]
    if write_icon_files:
        icons_root = data / "icons" / "hicolor"
        for sz in (32, 64, 128, 256, 512):
            src = icon_path(sz)
            if src is None or not src.exists():
                generated = write_icons(sizes=(sz,))[0]
                src = generated
            dst_dir = icons_root / f"{sz}x{sz}" / "apps"
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / f"{APP_ID}.png"
            shutil.copyfile(src, dst)
            files.append(str(dst))
        ico = icons_root / "scalable" / "apps"
        ico.mkdir(parents=True, exist_ok=True)

    refreshed = False
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(apps)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        refreshed = True
    if shutil.which("gtk-update-icon-cache") and (data / "icons" / "hicolor").exists():
        subprocess.run(["gtk-update-icon-cache", "-q", "-t", "-f", str(data / "icons" / "hicolor")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return {"ok": True, "files": files, "refreshed": refreshed,
            "hint": "OpenDive should now appear in your launcher/dock. Log out/in if it doesn't show yet."}


def uninstall(prefix: Path | None = None) -> list[str]:
    data = Path(prefix) if prefix else _data_home()
    removed = []
    for rel in (f"applications/{APP_ID}.desktop", f"applications/{APP_ID}-dock.desktop",
                "icons/hicolor/32x32/apps/opendive.png", "icons/hicolor/64x64/apps/opendive.png",
                "icons/hicolor/128x128/apps/opendive.png", "icons/hicolor/256x256/apps/opendive.png",
                "icons/hicolor/512x512/apps/opendive.png"):
        p = data / rel
        if p.exists():
            p.unlink()
            removed.append(str(p))
    return removed


def installed(prefix: Path | None = None) -> bool:
    data = Path(prefix) if prefix else _data_home()
    return (data / "applications" / f"{APP_ID}.desktop").exists()
