"""Icon, desktop-entry, installer-bundle and session-surface tests (headless)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive import desktop_entry, icon as od_icon, install as od_install
from opendive.app import AppState
from opendive.session import AMBER, CYAN, GREEN, GREY, RED, status_color


class TestIcon(unittest.TestCase):
    def test_shipped_sizes_exist_and_are_square_rgba(self):
        from PIL import Image

        for sz in (16, 32, 64, 128, 256, 512):
            p = od_icon.icon_path(sz)
            self.assertIsNotNone(p, f"missing icon for {sz}")
            self.assertTrue(p.exists(), f"{p} does not exist")
            im = Image.open(p)
            self.assertEqual(im.size, (sz, sz))
            self.assertEqual(im.mode, "RGBA")

    def test_make_icon_has_palette(self):
        im = od_icon.make_icon(96).convert("RGB")
        colors = {c for _, c in im.getcolors(96 * 96)}
        # bright moon/white present, lavender spark present, deep indigo tile present
        self.assertTrue(any(c[2] > 230 and c[0] > 200 for c in colors), "white moon missing")
        self.assertTrue(any(c[2] > 200 and c[0] > 140 and c[1] < 220 for c in colors), "lavender spark missing")
        self.assertTrue(any(sum(c) < 140 for c in colors), "indigo tile missing")

    def test_icon_path_prefers_at_least_requested(self):
        p = od_icon.icon_path(64)
        self.assertEqual(p.name, "icon-64.png")


class TestDesktopEntry(unittest.TestCase):
    def test_entries_have_required_fields(self):
        entries = desktop_entry.desktop_entries(exec_main="/usr/bin/opendive app",
                                                exec_dock="/usr/bin/opendive dock",
                                                icon="/tmp/opendive.png")
        main = entries[desktop_entry.MAIN_DESKTOP]
        self.assertIn("Exec=/usr/bin/opendive app", main)
        self.assertIn("Icon=/tmp/opendive.png", main)
        self.assertIn("StartupWMClass=OpenDive", main)
        self.assertIn("Categories=", main)
        self.assertIn("Actions=dock;", main)
        self.assertIn("Exec=/usr/bin/opendive dock", entries["dock"])

    def test_install_and_uninstall_in_temp_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = desktop_entry.install(prefix=Path(tmp))
            self.assertTrue(res["ok"])
            main = Path(tmp) / "applications" / "opendive.desktop"
            dock = Path(tmp) / "applications" / "opendive-dock.desktop"
            self.assertTrue(main.exists())
            self.assertTrue(dock.exists())
            self.assertIn("OpenDive", main.read_text())
            ico = Path(tmp) / "icons" / "hicolor" / "256x256" / "apps" / "opendive.png"
            self.assertTrue(ico.exists())
            self.assertTrue(desktop_entry.installed(prefix=Path(tmp)))
            removed = desktop_entry.uninstall(prefix=Path(tmp))
            self.assertFalse(main.exists())
            self.assertGreaterEqual(len(removed), 2)


class TestAppBundle(unittest.TestCase):
    def test_mac_bundle_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = od_install.mac_app_bundle(target_dir=Path(tmp), launcher="/usr/bin/opendive")
            self.assertTrue((bundle / "Contents" / "Info.plist").exists())
            exe = bundle / "Contents" / "MacOS" / "OpenDive"
            self.assertTrue(exe.exists())
            self.assertTrue(os.access(exe, os.X_OK))
            self.assertIn('"/usr/bin/opendive" app', exe.read_text())
            import plistlib

            with open(bundle / "Contents" / "Info.plist", "rb") as fh:
                pl = plistlib.load(fh)
            self.assertEqual(pl["CFBundleExecutable"], "OpenDive")
            self.assertEqual(pl["CFBundleName"], "OpenDive")

    def test_status_reports_fields(self):
        st = od_install.status()
        self.assertIn("platform", st)
        self.assertIn("bin_link", st)


class TestSessionSurface(unittest.TestCase):
    def test_status_colours(self):
        st = AppState()
        self.assertEqual(status_color(st), GREY)
        st.running = True
        self.assertEqual(status_color(st), CYAN)
        st.running = False
        st.last_status = "done"
        self.assertEqual(status_color(st), GREEN)
        st.last_status = "needs_user"
        self.assertEqual(status_color(st), AMBER)
        st.last_status = "error"
        self.assertEqual(status_color(st), RED)

    def test_dock_headless_is_clean_error(self):
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            self.skipTest("display present")
        from opendive.session import run_dock

        self.assertEqual(run_dock(), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
