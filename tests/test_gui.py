"""GTK smoke tests: they run only where GTK 4 + libadwaita and a display exist (CI uses xvfb) and are
skipped everywhere else, so the plain unit-test run needs no GTK."""
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
HAVE_GTK, WHY = False, "GTK 4 / libadwaita / display not available"
try:
    _tmp = tempfile.mkdtemp()                     # keep the real config, cache and history untouched
    for var in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        os.environ[var] = _tmp
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk
    HAVE_GTK = bool(Gtk.init_check())
except Exception as exc:                          # pragma: no cover
    WHY = f"GTK not importable: {exc}"

LINES = ["🆕 Example Fighter [USA]: tier VIII, BR 12.0 — release 2026-12-15",
         "📈 Example: Air AB 11.7 → 12.0; Air RB 11.7 → 12.0",
         "🖼️ New images: profile frames: anim_lights (30 frames 000–029)"]


def pump(ms=300):
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


@unittest.skipUnless(HAVE_GTK, WHY)
class Gui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("wt_gui_under_test", ROOT / "wt_datamine_gui.py")
        cls.gui = importlib.util.module_from_spec(spec)
        sys.modules["wt_gui_under_test"] = cls.gui
        spec.loader.exec_module(cls.gui)

        def no_network(*_a, **_k):
            raise cls.gui.wt.requests.RequestException("network disabled in tests")
        cls.gui.wt.requests.get = no_network
        cls.gui.wt.requests.post = no_network
        cls.win = Gtk.Window()
        cls.win.present()
        pump()

    def test_cards_render_to_a_real_image(self):
        tex = self.gui.lines_texture(self.win, LINES)
        self.assertGreater(tex.get_width(), 200)
        self.assertGreater(tex.get_height(), 100)
        self.assertTrue(bytes(tex.save_to_png_bytes().get_data()).startswith(b"\x89PNG"))

    def test_discord_pngs_are_split_and_valid(self):
        self.gui.APP_WINDOW[:] = [self.win]
        pngs = self.gui.discord_pngs(LINES * 20)            # 60 cards -> several pictures, each short enough to read
        self.assertGreater(len(pngs), 1)
        self.assertTrue(all(p.startswith(b"\x89PNG") for p in pngs))
        for p in pngs:                                       # PNG header: width, height (big endian) at bytes 16-24
            self.assertLessEqual(int.from_bytes(p[20:24], "big"), self.gui.DISCORD_IMG_MAX_H)

    def test_put_image_never_raises(self):
        tex = self.gui.lines_texture(self.win, LINES)
        self.assertTrue(self.gui.put_image(self.win, tex))

    def test_window_starts_without_network(self):
        app = self.gui.App()
        GLib.timeout_add(1500, lambda: (app.quit(), False)[1])
        app.run([])
        self.assertIsNotNone(app.win)


if __name__ == "__main__":
    unittest.main()
