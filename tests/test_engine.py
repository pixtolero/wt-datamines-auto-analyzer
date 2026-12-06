import re
import tempfile
import pathlib
import unittest

from tests.helpers import ROOT, COMMIT, FakeWebhook, gui_strings, load_engine, load_fixture

wt = load_engine()


class Release(unittest.TestCase):
    def test_changelog_has_the_current_version(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{wt.__version__}]", text)

    def test_version_format(self):
        self.assertRegex(wt.__version__, r"^\d+\.\d+\.\d+$")


class Highlights(unittest.TestCase):
    def test_split_highlight(self):
        icon, head, items = wt.split_highlight("🆕 F-35A [USA]: tier IX, BR 15.0 — release 2026-12-15")
        self.assertEqual((icon, head), ("🆕", "F-35A [USA]"))
        self.assertEqual(items, ["tier IX", "BR 15.0", "release 2026-12-15"])

    def test_highlight_text_inline_and_bullets(self):
        self.assertEqual(wt.highlight_text("🆕 A [USA]: tier V, BR 3.0"), "**A [USA]** — tier V · BR 3.0")
        long = wt.highlight_text("📈 MiG: " + "; ".join(f"Air AB {i} → {i + 1}" for i in range(8)))
        self.assertIn("\n• Air AB 0 → 1", long)

    def test_golden_big_update(self):
        """The 2.62.0.21 dump (5800 files, patches rebuilt locally): every new vehicle is listed."""
        fx = load_fixture()
        wt.raw_lines = lambda *_a: None
        d = wt.detail_notes(fx["files"], fx["sha"], resolve_names=False, parent_sha=fx["parent"])
        hl = d["__highlights__"]
        self.assertEqual(sum(1 for l in hl if l.startswith("🆕")), 37)
        unusual = next(l for l in hl if l.startswith("🚂"))
        self.assertIn("ussr_aero_nkl_26", unusual)
        self.assertTrue(any(l.startswith("🪖") for l in hl))
        imgs = d["__images__"]
        self.assertTrue(imgs and all(e.split("|", 1)[1].endswith(".png") for e in imgs))
        self.assertNotIn("__images__", wt.format_detail_markdown(d, None, full=True))

    def test_key_files_get_a_patch_first(self):
        for path in ("char.vromfs.bin_u/config/shop.blkx", "char.vromfs.bin_u/config/wpcost.blkx",
                     "char.vromfs.bin_u/config/unittags.blkx", "lang.vromfs.bin_u/lang/units.csv"):
            self.assertTrue(wt.KEY_PATCH_RE.search(path), path)
        self.assertFalse(wt.KEY_PATCH_RE.search("gamedata/units/tankmodels/x.blkx"))

    def test_progress_goes_to_the_registered_callback_only(self):
        got = []
        wt.set_progress(lambda f, k, kw: got.append((f, k, kw)))
        wt.progress(0.5, "p_diffs", n=3, total=9)
        wt.set_progress(None)
        wt.progress(0.9, "p_build")
        self.assertEqual(got, [(0.5, "p_diffs", {"n": 3, "total": 9})])


class DiscordLimits(unittest.TestCase):
    def setUp(self):
        wt.DISCORD_HIGHLIGHTS_ONLY = False
        self.hook = FakeWebhook(wt)

    def check_limits(self, payloads):
        for p in payloads:
            embeds = p.get("embeds", [])
            self.assertLessEqual(len(embeds), 10)
            self.assertLessEqual(sum(wt._embed_size(e) for e in embeds), 6000)
            for e in embeds:
                self.assertLessEqual(len(e.get("description", "")), 4096)
                self.assertLessEqual(len(e.get("title", "")), 256)

    def test_highlights_only_sends_everything_and_the_images(self):
        wt.DISCORD_HIGHLIGHTS_ONLY = True
        tmp = pathlib.Path(tempfile.mkdtemp())
        wt.PICS_DIR = tmp

        def fake_download(sha, paths):
            for p in paths:
                f = tmp / sha[:8] / p
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"\x89PNG")
        wt.download_images = fake_download
        hl = [f"🆕 Ship{i} [USA]: tier V, BR 3.{i % 10}" for i in range(120)] + \
             ["📈 MiG-29: Air AB 12.7 → 12.3", "🎉 Event: " + ", ".join(f"line {i}" for i in range(500)), "🔊 sound"]
        imgs = [f"S{i} · statcard|tex/ships/s{i}.png" for i in range(12)] + ["x|tex/a.dds"]
        ok = wt.send_discord_alert(COMMIT, {"N": [("a", "b")]}, [], [], False, [], None,
                                   {"__highlights__": hl, "__images__": imgs})
        self.assertTrue(ok)
        payloads = [p for p, _ in self.hook.sent]
        self.check_limits(payloads)
        text = "\n".join(e.get("description", "") for p in payloads for e in p.get("embeds", []))
        for i in range(120):                                       # nothing is dropped
            self.assertIn(f"**Ship{i} [USA]**", text)
        self.assertIn("MiG-29", text)
        self.assertIn("line 499", text)
        last_payload, last_files = self.hook.sent[-1]               # images: a message of their own, after the embeds
        self.assertEqual(len(last_files), 9)                        # max 9, png only
        self.assertFalse(last_payload.get("embeds"))
        self.assertTrue(all(n.endswith(".png") for n in last_files))
        self.assertTrue(all(not files and p.get("embeds") for p, files in self.hook.sent[:-1]))

    def test_highlights_only_without_highlight_sends_nothing(self):
        wt.DISCORD_HIGHLIGHTS_ONLY = True
        self.assertTrue(wt.send_discord_alert(COMMIT, {}, [], [], False, [], None, {"Infantry": ["x"]}))
        self.assertEqual(self.hook.sent, [])

    def test_normal_mode_is_capped_and_says_so(self):
        details = {"__highlights__": ["🆕 A [USA]: tier V, BR 3.0"]}
        for i in range(600):
            details[f"Game parameters (p{i})"] = [f"param {j} changed from {j} to {j + 1}" for j in range(6)]
        ok = wt.send_discord_alert(COMMIT, {"NEW VEHICLE": [("added", "a/b.blkx")]}, ["A"], [], False, [], None, details)
        self.assertTrue(ok)
        self.assertLessEqual(len(self.hook.sent), wt.DISCORD_MAX_MESSAGES)
        self.check_limits([p for p, _ in self.hook.sent])
        last = self.hook.sent[-1][0]["embeds"][-1]["description"]
        self.assertIn("not shown", last)
        first_titles = [e.get("title", "") for e in self.hook.sent[0][0]["embeds"]]
        self.assertTrue(any(t.startswith("🆕") for t in first_titles))   # highlights come first

    def test_header_summary_is_compact(self):
        sections = [(f"🔬 s{i}", 1, ["x"]) for i in range(500)]
        msgs = wt.discord_messages(COMMIT, sections, "t")
        self.assertLess(len(msgs[0][0]["description"]), 200)


class I18n(unittest.TestCase):
    def test_progress_and_export_strings_exist_in_every_language(self):
        strings = gui_strings()
        keys = ["p_fetch", "p_files", "p_diffs", "p_shop", "p_classify", "p_build", "p_finish",
                "hl_copy_md", "hl_copy_img", "hl_md_copied", "hl_img_copied", "hl_img_fail"]
        for lang, table in strings.items():
            for k in keys:
                self.assertIn(k, table, f"{lang} lacks {k}")
        self.assertIn("{n}", strings["fr"]["p_diffs"])
        self.assertIn("{page}", strings["de"]["p_files"])

    def test_every_literal_tr_key_exists_in_english(self):
        src = (ROOT / "wt_datamine_gui.py").read_text(encoding="utf-8")
        used = set(re.findall(r'\btr\(\s*"([a-z_0-9]+)"\s*[,)]', src))
        missing = sorted(k for k in used if k not in gui_strings()["en"])
        self.assertEqual(missing, [])

    def test_engine_progress_keys_are_translated(self):
        src = (ROOT / "wt_datamine_watch.py").read_text(encoding="utf-8") + \
            (ROOT / "wt_datamine_gui.py").read_text(encoding="utf-8")
        used = set(re.findall(r'progress\([^"\n]*"(p_[a-z]+)"', src))
        self.assertTrue(used)
        self.assertEqual(sorted(k for k in used if k not in gui_strings()["en"]), [])


if __name__ == "__main__":
    unittest.main()
