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
        self.assertFalse(any("UI scripts" in l for l in hl))        # UI reworks are not highlights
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

    def test_sample_message_covers_every_category_and_sends_one_image(self):
        self.assertFalse(wt.send_discord_test() if not wt.DISCORD_WEBHOOK_URL else False)
        wt.DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/1/x"
        self.assertTrue(wt.send_discord_test())
        payloads = [p for p, _ in self.hook.sent]
        self.check_limits(payloads)
        titles = " ".join(e.get("title", "") for p in payloads for e in p.get("embeds", []))
        for icon in ("🆕", "📈", "🛒", "🚂", "🪖", "🎉", "🔊"):
            self.assertIn(icon, titles)
        files = self.hook.sent[-1][1]
        self.assertEqual(files, ["sample.png"])

    def test_sample_png_is_valid(self):
        png = wt._sample_png(8, 4)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n") and png.endswith(b"IEND\xaeB`\x82"))

    def test_header_summary_is_compact(self):
        sections = [(f"🔬 s{i}", 1, ["x"]) for i in range(500)]
        msgs = wt.discord_messages(COMMIT, sections, "t")
        self.assertLess(len(msgs[0][0]["description"]), 200)


class SoundStudio(unittest.TestCase):
    OLD = {"banks": {"presets": {"master": {"a": {"async": True}}}}, "speechSound": {"targetEvents": {"T-72": "T72", "Tiger": "tiger"}},
           "misc": {"treeDist": 50.0}}
    NEW = {"banks": {"presets": {"master": {"a": {"async": True}, "showroom": {"async": True}}}},
           "speechSound": {"targetEvents": {"*_t_72*": "T72", "*_tiger_*": "tiger"}},
           "misc": {"treeDist": 60.0, "occlusion": False},
           "engine_x": {"effects": {"path": "aircraft/engines", "eventStart": "engine_start"},
                        "outside": {"eventBack": "engine_x"}},
           "flag": True}

    def test_structural_diff_lists_everything(self):
        lines = wt.sound_studio_diff(self.OLD, self.NEW)
        text = "\n".join(lines)
        self.assertIn("1 new sound definition in sound_studio.blkx: engine_x (path: aircraft/engines, events: engine_start, engine_x)", text)
        self.assertIn("1 new sound setting in sound_studio.blkx: flag = true", text)
        self.assertIn("+ presets › master › showroom", text)
        self.assertIn("treeDist: 50.0 → 60.0", text)
        self.assertIn("+ occlusion = false", text)
        self.assertIn("− targetEvents › T-72, Tiger", text)
        self.assertIn("+ targetEvents › *_t_72* = T72, *_tiger_* = tiger", text)

    def test_lines_survive_split_highlight(self):
        for line in wt.sound_studio_diff(self.OLD, self.NEW):
            icon, head, items = wt.split_highlight(line)
            self.assertEqual(icon, "🔊")
            self.assertTrue(items)
        only_one = [l for l in wt.sound_studio_diff({"a": {}}, {"a": {}, "b": {"path": "p", "event": "e1"}})][0]
        self.assertEqual(len(wt.split_highlight(only_one)[2]), 1)     # the commas inside stay in one item

    def test_sound_notes_work_without_a_patch(self):
        old, new = self.OLD, self.NEW
        wt.fetch_raw_json = lambda ref, path: old if ref == "p" else new
        files = [{"path": "aces.vromfs.bin_u/config/sound_studio.blkx", "status": "modified", "changes": 99}]
        lines = wt.sound_notes(files, "s", "p")
        self.assertTrue(any("engine_x" in l for l in lines))
        self.assertEqual(wt.sound_notes(files), [])                    # no patch, no sha: nothing to read


class Versions(unittest.TestCase):
    def test_changes_are_detected_per_branch(self):
        old = {"dev": "2.62.0.20", "wip": "2.61.0.64", "reg": "2.61.0.64"}
        new = {"dev": "2.62.0.21", "wip": "2.61.0.65", "reg": "2.61.0.64"}
        self.assertEqual(wt.version_changes(old, new),
                         [("dev", "2.62.0.20", "2.62.0.21"), ("wip", "2.61.0.64", "2.61.0.65")])

    def test_first_run_and_failed_download_do_not_notify(self):
        self.assertEqual(wt.version_changes({}, {"dev": "1.0.0.1", "wip": "1.0.0.1"}), [])
        self.assertEqual(wt.version_changes({"dev": "1.0.0.1"}, {"dev": None}), [])

    def test_discord_announcement(self):
        wt.DISCORD_HIGHLIGHTS_ONLY = False
        hook = FakeWebhook(wt)
        self.assertTrue(wt.send_discord_versions([("reg", "2.61.0.64", "2.62.0.1")]))
        embed = hook.sent[0][0]["embeds"][0]
        self.assertIn("Regular live", embed["description"])
        self.assertIn("2.62.0.1", embed["description"])
        self.assertFalse(wt.send_discord_versions([]))


class Network(unittest.TestCase):
    class Resp:
        def __init__(self, code=200, headers=None, body=None):
            self.status_code, self.headers, self._body, self.text = code, headers or {}, body, ""

        def json(self):
            return self._body

        def raise_for_status(self):
            if self.status_code >= 400:
                raise wt.requests.HTTPError(str(self.status_code))

    def script(self, responses):
        it = iter(responses)
        calls = []

        def fake(url, **kw):
            calls.append(url)
            r = next(it)
            if isinstance(r, Exception):
                raise r
            return r
        wt.requests.get = fake
        return calls

    def test_transient_errors_are_retried(self):
        calls = self.script([wt.requests.ConnectionError("x"), self.Resp(503), self.Resp(200, body=[1])])
        self.assertEqual(wt.github_get("https://api"), [1])
        self.assertEqual(len(calls), 3)
        self.assertIsNone(wt.LAST_NET_ERROR)

    def test_offline_gives_up_with_a_clear_reason(self):
        calls = self.script([wt.requests.ConnectionError("x")] * (wt.NET_RETRIES + 1))
        self.assertIsNone(wt.github_get("https://api"))
        self.assertEqual(len(calls), wt.NET_RETRIES + 1)
        self.assertEqual(wt.LAST_NET_ERROR[0], "net_offline")

    def test_rate_limit_is_not_retried_and_reports_minutes(self):
        calls = self.script([self.Resp(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"})])
        self.assertIsNone(wt.github_get("https://api"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(wt.LAST_NET_ERROR[0], "net_rate_limit")
        self.assertGreaterEqual(wt.LAST_NET_ERROR[1]["minutes"], 1)

    def test_bad_token(self):
        self.script([self.Resp(401)])
        self.assertIsNone(wt.github_get("https://api"))
        self.assertEqual(wt.LAST_NET_ERROR[0], "net_auth")

    def test_discord_retries_429_then_reports_a_deleted_webhook(self):
        hook = FakeWebhook(wt)
        codes = iter([429, 204])

        class R:
            text = ""

            def __init__(self, code):
                self.status_code = code

            def json(self):
                return {"retry_after": 0.1}
        wt.requests.post = lambda *a, **k: R(next(codes))
        self.assertTrue(wt._discord_post({"content": "x"}))
        wt.requests.post = lambda *a, **k: R(404)
        self.assertFalse(wt._discord_post({"content": "x"}))
        self.assertEqual(wt.LAST_NET_ERROR, ("net_webhook", {"code": 404}))
        del hook


class Gist(unittest.TestCase):
    """Camouflage unlocks (skins.blkx), economy notes and the parallel diff prefetch."""
    PATH = "char.vromfs.bin_u/config/skins.blkx"

    def _skins(self, cost):
        patch = ('@@ -1,1 +1,6 @@\n+  "us_x/ragtag": {\n+    "costGold": %s\n+  },\n'
                 '+  "us_x/grey": {\n+    "costGold": %s\n+  },\n') % (cost, cost)
        return [{"path": self.PATH, "patch": patch}]

    def test_skin_costs_are_parsed(self):
        self.assertEqual(wt.skin_unlock_notes(self._skins(200)), {"us_x": [("ragtag", 200), ("grey", 200)]})

    def test_skin_highlight_wording(self):
        for cost, tail in ((200, "200 GE each"), (0, "free"), (-1, "not sold for GE")):
            hl = []
            try:
                wt.build_highlights(self._skins(cost), {}, {}, {}, [], {}, {}, None)
            except Exception:
                pass
            out = wt.build_highlights(self._skins(cost), {}, {}, {}, [], {}, {})
            text = "\n".join(out if isinstance(out, list) else out[0] if out else [])
            self.assertIn(tail, text)
            self.assertNotIn("-1 GE", text)

    def test_parallel_prefetch_keeps_working(self):
        calls = []
        orig = wt.raw_lines
        wt.raw_lines = lambda ref, path: calls.append((ref, path)) or ["a"]
        try:
            files = [{"path": "x/a.blkx", "status": "modified", "patch": ""}]
            wt.fill_missing_patches(files, "new", "old")
        finally:
            wt.raw_lines = orig
        self.assertTrue(all(r in ("new", "old") for r, _ in calls))


class ImageGroup(unittest.TestCase):
    def _hl(self, paths):
        files = [{"path": p, "status": "added", "patch": ""} for p in paths]
        return [h for h in wt.build_highlights(files, {}, {}, {}, [], {}, {}) if h.startswith("🖼")]

    def test_frames_collapse_and_share_one_card(self):
        paths = [f"x/avatar_frames/frame_anim_lights_{i:03d}.png" for i in range(30)]
        paths += ["x/tex.vromfs.bin_u/tanks/us_m1.png"]
        out = self._hl(paths)
        self.assertEqual(len(out), 1)
        self.assertIn("30 frames 000–029", out[0])
        self.assertNotIn("lights_001", out[0])

    def test_single_kind_uses_it_as_title(self):
        out = self._hl([f"x/avatar_frames/frame_a_{i}.png" for i in range(3)])
        self.assertTrue(out[0].startswith("🖼️ New profile frames: "))


class WeaponsAndMods(unittest.TestCase):
    def _hl(self, out):
        return wt.build_highlights([], {}, {}, {}, [], {}, out)

    def test_weapons_are_grouped_by_identical_change(self):
        out = {"Weapon: il_python_5, Weapon: us_aim9x": ["lockMode: LOBL → LOAL+LOBL", "rangeBand1: 9000 → 6765 (-25%)"],
               "Weapon: aksu_74": ["gun_offset_up: -0.01 → -0.06"]}
        hl = [h for h in self._hl(out) if h.startswith("🚀")]
        self.assertEqual(len(hl), 1)
        self.assertIn("{{w:il_python_5}}, {{w:us_aim9x}}", hl[0])
        self.assertNotIn("aksu_74", hl[0])

    def test_modification_changes_per_vehicle(self):
        out = {"MiG-35": ["removed a: tier 1, modClass weapon", "added b: tier 1, modClass weapon",
                          "removed c: tier 2, modClass weapon", "added c: prevModification b, tier 2, modClass weapon",
                          "removed throttle"]}
        hl = [h for h in self._hl(out) if h.startswith("🔧")]
        self.assertEqual(len(hl), 1)
        self.assertIn("removed: {{m:a}}", hl[0])
        self.assertIn("added: {{m:b}}", hl[0])
        self.assertIn("requirements changed: {{m:c}}", hl[0])
        self.assertNotIn("throttle", hl[0])


class Economy(unittest.TestCase):
    def test_summary_counts_and_averages(self):
        out = {"A": ["economy: repair cost AB 100 → 110, repair cost RB 200 → 190"],
               "B": ["economy: repair cost AB 100 → 120"]}
        hl = [h for h in wt.build_highlights([], {}, {}, {}, [], {}, out) if h.startswith("💰")]
        self.assertEqual(len(hl), 1)
        self.assertIn("2 vehicles", hl[0])
        self.assertIn("repair cost AB: 2↑ 0↓ (avg +15.0%)", hl[0])
        self.assertIn("repair cost RB: 0↑ 1↓", hl[0])


class NewHighlights(unittest.TestCase):
    def _hl(self, out, icon):
        return [h for h in wt.build_highlights([], {}, {}, {}, [], {}, out) if h.startswith(icon)]

    def test_new_and_removed_loadouts(self):
        out = {"Weapon preset: a_default": ["added file (36 lines)"], "Weapon preset: b_old": ["removed file (9 lines)"]}
        self.assertIn("a_default", self._hl(out, "🧰 New")[0])
        self.assertIn("b_old", self._hl(out, "🧰 Removed")[0])

    def test_new_texts_card(self):
        out = {"new control texts": ['"Increase MFD brightness"'], "new mission title text": ['"Christmas Cologne"\n    - long']}
        hl = self._hl(out, "📝")[0]
        self.assertIn("control: Increase MFD brightness", hl)
        self.assertIn("mission title: Christmas Cologne", hl)
        self.assertNotIn("long", hl)

    def test_ammo_and_dedupe(self):
        out = {"{{a}}": ["bullets: 30 → 48 (+60%)"], "{{b}}": ["bullets: 30 → 48 (+60%)"]}
        hl = self._hl(out, "🔫")[0]
        self.assertEqual(wt._dedupe_names(hl.replace("{{a}}", "F-35A").replace("{{b}}", "▄F-35A")),
                         "🔫 Gun / ammo changes: F-35A: bullets: 30 → 48 (+60%)")
        self.assertEqual(wt._dedupe_names("🖼️ New images: vehicle art (3 files each: icon): X, X, Y"),
                         "🖼️ New images: vehicle art (3 files each: icon): X, Y")


class Wording(unittest.TestCase):
    def test_reworked_weapon(self):
        out = {"Weapon: fr_mica_ir": ["large change: +334/−353 lines"]}
        hl = [h for h in wt.build_highlights([], {}, {}, {}, [], {}, out) if h.startswith("🚀")]
        self.assertIn("reworked (+334/−353 lines)", hl[0])

    def test_group_labels(self):
        self.assertEqual(wt._group_label(["Weapon preset: a", "Weapon preset: b"]), "loadouts with the same change")
        self.assertEqual(wt._group_label(["M1A1", "T-72"]), "vehicles / units with the same change")


class Updates(unittest.TestCase):
    class _R:
        def __init__(self, tag, status=200):
            self.status_code, self._tag = status, tag
        def json(self):
            return {"tag_name": self._tag, "html_url": "https://example.test/r"}

    def _latest(self, resp, current):
        orig = wt.http_get
        wt.http_get = resp
        try:
            return wt.latest_release(current)
        finally:
            wt.http_get = orig

    def test_newer_release_is_reported(self):
        self.assertEqual(self._latest(lambda *a, **k: self._R("v1.5.10"), "1.5.9"), ("v1.5.10", "https://example.test/r"))

    def test_same_or_older_release_is_ignored(self):
        self.assertIsNone(self._latest(lambda *a, **k: self._R("v1.5.9"), "1.5.9"))
        self.assertIsNone(self._latest(lambda *a, **k: self._R("v1.5.2"), "1.5.9"))

    def test_network_failure_is_silent(self):
        def boom(*a, **k):
            raise OSError("down")
        self.assertIsNone(self._latest(boom, "1.5.9"))
        self.assertIsNone(self._latest(lambda *a, **k: self._R("v9", 404), "1.5.9"))


class Prefs(unittest.TestCase):
    def test_categories(self):
        d = {"__highlights__": ["📈 BR changes: x", "💰 Economy: 2"]}
        self.assertTrue(wt.matches_categories(d, None))
        self.assertTrue(wt.matches_categories(d, {"br"}))
        self.assertFalse(wt.matches_categories(d, {"vehicles", "sounds"}))
        self.assertEqual(wt.highlight_category("🖼️ New images: x"), "images")
        self.assertEqual(wt.highlight_category("❓ ?"), "other")

    def test_history_round_trip(self):
        import tempfile, pathlib
        p = pathlib.Path(tempfile.mkdtemp()) / "h.json"
        res = {"commit": {"sha": "abc", "date": "2026-01-01"}, "details": {"__highlights__": ["x"]}, "found": {"a"}, "files": [{"path": "p", "patch": "x" * 1000}]}
        wt.history_save(p, {"abc": res})
        back = wt.history_load(p)
        self.assertEqual(back["abc"]["details"]["__highlights__"], ["x"])
        self.assertEqual(wt.history_load(p.with_name("missing.json")), {})
        self.assertNotIn("patch", back["abc"]["files"][0])

    def test_token_header(self):
        wt.apply_token("ghp_x")
        self.assertEqual(wt.HEADERS["Authorization"], "Bearer ghp_x")
        wt.apply_token("")
        self.assertNotIn("Authorization", wt.HEADERS)


class DiscordImage(unittest.TestCase):
    def test_highlights_go_out_as_pngs_when_enabled(self):
        sent = []
        orig = (wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL)
        wt._discord_post = lambda payload, paths=None: sent.append((payload, [p.name for p in paths or []])) or True
        wt.DISCORD_AS_IMAGE, wt.DISCORD_WEBHOOK_URL = True, "https://discord.com/api/webhooks/1/x"
        wt.DISCORD_RENDERER = lambda lines: [b"\x89PNG1", b"\x89PNG2"]
        try:
            commit = {"sha": "a" * 40, "message": "Title", "url": "u", "author": "x", "date": "2026-01-01"}
            ok = wt.send_discord_alert(commit, {}, [], [], False, [], None, {"__highlights__": ["🆕 X"]})
        finally:
            wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL = orig
        self.assertTrue(ok)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("embeds", sent[0][0])
        self.assertNotIn("http", sent[0][0]["content"])
        self.assertNotIn("username", sent[0][0])
        self.assertEqual(sent[0][1], ["highlights-1.png", "highlights-2.png"])

    def test_many_pngs_are_sent_ten_per_message(self):
        sent = []
        orig = (wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL, wt.time.sleep)
        wt._discord_post = lambda payload, paths=None: sent.append((payload, len(paths or []))) or True
        wt.time.sleep = lambda s: None
        try:
            commit = {"sha": "a" * 40, "message": "Title", "url": "u", "author": "x", "date": "2026-01-01"}
            ok = wt.send_discord_pngs(commit, [b"p"] * 23, [])
        finally:
            wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL, wt.time.sleep = orig
        self.assertTrue(ok)
        self.assertEqual([n for _, n in sent], [10, 10, 3])
        self.assertIn("content", sent[0][0])
        self.assertNotIn("content", sent[1][0])

    def test_render_failure_falls_back_to_embeds(self):
        sent = []
        orig = (wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL)
        wt._discord_post = lambda payload, paths=None: sent.append(payload) or True
        wt.DISCORD_AS_IMAGE, wt.DISCORD_WEBHOOK_URL = True, "https://discord.com/api/webhooks/1/x"
        wt.DISCORD_RENDERER = lambda lines: 1 / 0
        try:
            commit = {"sha": "a" * 40, "message": "Title", "url": "u", "author": "x", "date": "2026-01-01"}
            wt.send_discord_alert(commit, {}, [], [], False, [], None, {"__highlights__": ["🆕 X"]})
        finally:
            wt._discord_post, wt.DISCORD_AS_IMAGE, wt.DISCORD_RENDERER, wt.DISCORD_WEBHOOK_URL = orig
        self.assertTrue(sent and "embeds" in sent[0])


class TechTreeAndLoadouts(unittest.TestCase):
    def test_tier_move_and_loadouts(self):
        out = {"Tang": ["rank: 3 → 5"], "XXI": ["rank: 3 → 5"],
               "J-35": ["loadout changes — loadouts: a, b (+2); weapons: x"],
               "F-16": ["loadout changes — loadouts: c, d (+2)"]}
        hl = wt.build_highlights([], {}, {}, {}, [], {}, out)
        self.assertIn("🌳 Tech tree: Tang, XXI: tier III → V", hl)
        lo = [h for h in hl if h.startswith("🧰 Loadout")][0]
        self.assertIn("J-35, F-16: 4 loadouts changed", lo)

    def test_updated_art(self):
        files = [{"path": "atlases.vromfs.bin_u/units/germ_jagdtiger.png", "status": "modified", "patch": ""}]
        hl = [h for h in wt.build_highlights(files, {}, {}, {}, [], {}, {}) if h.startswith("🖼")]
        self.assertIn("updated vehicle art", hl[0])


class Regression(unittest.TestCase):
    """Offline replays of real commits (patches missing from the dump are not rebuilt): the highlights
    must keep their shape, so a refactor cannot silently drop a category."""
    EXPECT = {
        "dump_2.62.0.25.json.gz": (("🧩", "🎨", "🖼️", "🧰", "🔫", "📝", "🔧", "🔊"),
                                   ["ussr_t_80bv_rm", "m:us_agm_84h", "bullets: 183 → 210"]),
        "dump_2.62.0.27.json.gz": (("🖼️", "🧰 New loadouts", "🧰 Removed loadouts", "🧰 New weapons", "🔫", "🚀", "🔧"),
                                   ["30 frames 000–029", "f_35a_aim_120c_beast_mode", "bullets: 30 → 48 (+60%)",
                                    "recoilMultiplier"]),
        "dump_2.62.0.29.json.gz": (("🛒", "🧩", "🖼️", "📝"),
                                   ["PRE-ORDER pack: F-4F KWS LV WTD 61", "germ_sub_type_9c_40", "j_35", "Garrison soldier"]),
        "dump_2.62.0.33.json.gz": (("🛒", "🆕", "🖼️", "💰", "🎯", "🛠", "✈️", "🛡️", "🚢", "📡", "🧰", "🔫", "🚀"),
                                   ["research cost (RP) 26000 → 13000", "Kamchatka Nuclear Escalation TDM",
                                    "AN/APG-81", "(Arena)", "smoke screen added",
                                    "damage control added", "wing geometry, drag / lift", "fuel tanks"]),
        "dump_2.62.0.34.json.gz": (("🔧", "📡", "🚀", "🎯"),
                                   ["Submarine spawns removed from: Dover", "Airfield settings edited on",
                                    "Sensors changed: ", "8 weapons (", "EF 2000 Block 10, EF 2000a: modifications"]),
    }

    def _highlights(self, name):
        fx = load_fixture(name)
        wt.raw_lines = lambda *_a: None
        wt.fetch_raw_json = lambda *_a: None
        return wt.detail_notes(fx["files"], fx["sha"], resolve_names=False, parent_sha=fx["parent"])["__highlights__"]

    def test_every_dump_keeps_its_highlights(self):
        for name, (icons, needles) in self.EXPECT.items():
            hl = self._highlights(name)
            text = "\n".join(hl)
            for icon in icons:
                with self.subTest(dump=name, icon=icon):
                    self.assertTrue(any(l.startswith(icon) for l in hl), f"no {icon} highlight")
            for needle in needles:
                with self.subTest(dump=name, needle=needle):
                    self.assertIn(needle, text)


class BrCards(unittest.TestCase):
    def test_br_changes_are_grouped_and_penalties_detailed(self):
        rep = {"modes": {"Air RB": [("a", 14.7, "14.7 - 15.0"), ("b", 14.7, "14.7 - 15.0"), ("c", 14.0, "14.0 - 14.3")]},
               "penalties": {"a": [("us_aim_9x", None, 9)], "b": [("us_aim_9x", None, 9)], "c": [("il_python_4", None, 9)]}}
        hl = wt.build_highlights([], {}, {}, rep, [], {}, {})
        br = [h for h in hl if h.startswith("📈")]
        self.assertEqual(len(br), 3)
        self.assertIn("{{a}}, {{b}}: Air RB", br[0])
        pen = [h for h in br if "BR penalties: " in h][0]
        self.assertIn("{{m:us_aim_9x}} +3.0 ({{a}}, {{b}})", pen)


class GroundAndMass(unittest.TestCase):
    def test_anti_air_flight_mass_and_big_rework(self):
        out = {"215 vehicles / units with the same change": ["accuracyAir: 0 → 1"],
               "T-80B, T-72": ["added targetPriority: [0, 1]"] * 1,
               "AJ37": ["empty mass: 10900 → 10200 (-6%)"],
               "Jagdtiger": ["heavily reworked: 473 lines changed (diff too large for the API)"]}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        self.assertIn("Anti-air targeting added to the guns of 217 ground", hl)
        self.assertIn("AJ37: empty mass 10900 → 10200 kg", hl)
        self.assertIn("Jagdtiger — model / armour data reworked", hl)


class CompactCards(unittest.TestCase):
    def test_sounds_and_ir_multipliers_are_merged(self):
        snd = ["🔊 Sound changed in a.blkx: TrackSoundName x → y", "🔊 Sound changed in b.blkx: TrackSoundName x → y"]
        out = {"Weapon: ir_reduce_multipliers_a_129, Weapon: ir_reduce_multipliers_ah_1g": ["added file"]}
        hl = wt.build_highlights([], {}, {}, {}, [], {}, out, None, snd)
        self.assertIn("🔊 Sound changed in a, b: TrackSoundName x → y", hl)
        self.assertTrue(any(h.startswith("🛩️ IR brightness multipliers added for 2") for h in hl))


class SkinFamilies(unittest.TestCase):
    def test_nation_variants_are_merged(self):
        sk = {"f_35a_raaf": [("a", 200), ("b", 200)], "f_35a_jp": [("c", 200)], "f_35i_adir": [("d", 200)],
              "x_1": [("e", 200)], "y_2": [("e", 200)], "z_3": [("e", 200)]}
        orig = wt.skin_unlock_notes
        wt.skin_unlock_notes = lambda files: sk
        try:
            hl = wt.build_highlights([], {}, {}, {}, [], {}, {}, None, [])
        finally:
            wt.skin_unlock_notes = orig
        self.assertTrue(any("{{f_35a_raaf}} ×3 (2 variants)" in h for h in hl))


class SmallDumps(unittest.TestCase):
    def test_hidden_br_night_vision_and_fpv_thermal(self):
        out = {"Fokker D.VII": ["BR is no longer hidden"],
               "Weapon: su_kh_59mk2, Weapon: us_agm_154c1_jsow": ["hasNightVision: false → true"],
               "12 vehicles / units with the same change": ["added fpvShellThermal: resolution 800–600", "applies to: AV-8B (NA), MiG-35"]}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        self.assertIn("📈 BR no longer hidden: Fokker D.VII", hl)
        self.assertIn("🎯 Night vision enabled in FPV mode: {{w:su_kh_59mk2}}, {{w:us_agm_154c1_jsow}}", hl)
        self.assertIn("added to 2 aircraft: AV-8B (NA), MiG-35", hl)


class AttachImagesOption(unittest.TestCase):
    def test_images_are_left_out_when_the_option_is_off(self):
        seen = []
        orig = (wt.post_discord_messages, wt.DISCORD_ATTACH_IMAGES, wt.DISCORD_HIGHLIGHTS_ONLY, wt.highlight_attachments)
        wt.post_discord_messages = lambda msgs, att: seen.append(list(att)) or True
        wt.highlight_attachments = lambda *a, **k: ["x.png"]
        wt.DISCORD_HIGHLIGHTS_ONLY = True
        try:
            commit = {"sha": "a" * 40, "message": "m", "url": "", "author": "x", "date": ""}
            det = {"__highlights__": ["🆕 New vehicles: A"], "__images__": ["x"]}
            for flag, expected in ((True, ["x.png"]), (False, [])):
                wt.DISCORD_ATTACH_IMAGES = flag
                wt.send_discord_alert(commit, {}, [], [], False, ["y.png"], None, det)
                self.assertEqual(seen[-1], expected)
        finally:
            (wt.post_discord_messages, wt.DISCORD_ATTACH_IMAGES, wt.DISCORD_HIGHLIGHTS_ONLY, wt.highlight_attachments) = orig


class PreferencesMarkup(unittest.TestCase):
    def test_category_rows_escape_ampersands(self):
        src = (ROOT / "wt_datamine_gui.py").read_text(encoding="utf-8")
        self.assertIn('Adw.SwitchRow(title=GLib.markup_escape_text(tr("cat_" + cat))', src)


class Dump27(unittest.TestCase):
    def test_sensor_count_player_slots_and_alarm(self):
        names = [f"Sensor: s{i}" for i in range(29)]
        out = {"29 sensors with the same change": ["range1: 100000 → 35000 (-65%)", "applies to: " + ", ".join(names)],
               "Missions": ["eastern_europe_infcon: added 64 list entries: t1_player33 … t2_player64 (64)"],
               "Entity templates: nuclear_escalation/common": ["added nuclear_sound_alarm_object: _use replicating"]}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        self.assertIn("29 sensors (s0, s1, s2, +26): range1", hl)
        self.assertIn("Eastern Europe Infcon: player slots raised to 64 per team", hl)
        self.assertIn("Nuclear Escalation: nuclear alarm sound added", hl)


class Dumps28To30(unittest.TestCase):
    def test_launcher_popup_designation_and_profile_background(self):
        out = {"MMPM": ["battlePositionSpeed: 8 → 50 (+525%)"],
               "VN20 (TP)": [f"added spall_liner_0{i}_dm: {{}}" for i in range(4, 9)],
               "Popups": ["new popup: Survey"],
               "10 sensors with the same change": ["added setDesignationSourceType: {}", "applies to: " + ", ".join(f"Sensor: s{i}" for i in range(10))],
               "New profile header texts": ["“Carrier-based Santa”"]}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        self.assertIn("MMPM: max speed with the launcher unfolded 8 → 50 km/h", hl)
        self.assertIn("VN20 (TP): 5 spall liners added", hl)
        self.assertIn("📣 New popup: Survey", hl)
        self.assertIn("designation source type set on 10 sensors", hl)
        self.assertIn("🎨 New profile background: Carrier-based Santa", hl)


class Dumps32And33(unittest.TestCase):
    def test_camo_type_and_new_title(self):
        out = {"Game parameters (skinslocations.blkx)": ["added germ_hummel/default: camoType desert", "added cn_vn_20/digital: camoType desert"],
               "Event unlocks": ["new title: title_aerosledger"], "new regional_titles text": ['"Aerosledger"']}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        self.assertIn("🎨 Camouflage type set to desert: {{germ_hummel}} (default), {{cn_vn_20}} (digital)", hl)
        self.assertIn("🏷️ New title: Aerosledger", hl)


class Dumps36To40(unittest.TestCase):
    def test_new_vehicles_grouped_hidden_and_new_missions(self):
        new_v = {f"f_16c_block_50_{c}": (c, ["tier 8", "BR: AB 13.7 / RB 14.0 / SB 14.0"]) for c in ("us", "de", "uk")}
        out = {"T-34-85 (TPO-50)": ["added hideFeature: !Marketplace"],
               "Missions": ["air_northern_islands_bfd_norespawn: added mission file (1174 lines)",
                            "template_airfields_high_ranks: added mission file (10 lines)"]}
        hl = wt.build_highlights([], new_v, {}, {}, [], {}, out)
        news = [h for h in hl if h.startswith("🆕")]
        self.assertEqual(len(news), 1)
        self.assertTrue(all("{{f_16c_block_50_" + c + "}}" in news[0] for c in ("us", "de", "uk")))
        self.assertIn("🛒 Hidden unless owned or Marketplace is available: T-34-85 (TPO-50)", hl)
        self.assertIn("🎯 New mission files: air_northern_islands_bfd_norespawn", hl)


class RawIdsHidden(unittest.TestCase):
    def test_sensor_line_uses_placeholders_and_dedupes(self):
        hl = wt.build_highlights([], {}, {}, {}, [], {}, {"Sensor: x": ["added 2 list entries: f_16c_block_50_killstreak; f_16c_block_50_germany_killstreak"]})
        self.assertIn("{{f_16c_block_50_killstreak}}", hl[0])
        self.assertEqual(wt._dedupe_names("📡 Sensors: 53 sensors list F-16CM, F-16CM, F-16CM in their detection lists"),
                         "📡 Sensors: 53 sensors list F-16CM in their detection lists")

    def test_killstreak_and_tutorial_loadouts_are_counted(self):
        out = {f"Weapon preset: {i}": ["added file"] for i in ("f_16c_1xb61", "f_16c_killstreak_b61", "fa_18e_aim_tutorial")}
        line = [h for h in wt.build_highlights([], {}, {}, {}, [], {}, out) if h.startswith("🧰")][0]
        self.assertEqual(line, "🧰 New loadout: f_16c_1xb61 (+2 killstreak / tutorial variants)")
        for lang in ("fr", "it", "es", "de", "ru"):
            self.assertNotIn("variants", wt.localize_highlight(line, lang))


class HomePage(unittest.TestCase):
    def _res(self, sha, date, hl, new=None):
        d = {"__highlights__": hl}
        if new:
            d["__new__"] = new
        return {"commit": {"sha": sha, "date": date, "message": sha}, "details": d}

    def test_summary(self):
        import wt_datamine_home as home
        cache = {"a": self._res("a", "2026-12-20T00:00:00Z", ["🎯 old"]),
                 "b": self._res("b", "2026-12-28T00:00:00Z",
                                ["📈 BR penalties: x", "💰 budget", "📣 New banner: Sledge (2026-12-23 → 2027-01-02); Gone (2026-01-01 → 2026-01-02)"])}
        s = home.home_summary(cache, "2026-12-25T00:00:00Z", "2026-12-30")
        self.assertTrue(s["is_new"])
        self.assertEqual([l for l, _ in s["notable"]], ["💰 budget"])
        self.assertEqual(len(s["br"]), 1)
        self.assertEqual([b[0] for b in s["banners"]], ["Sledge"])
        first = home.home_summary(cache, "", "2026-12-30")
        self.assertFalse(first["is_new"])
        self.assertEqual(first["count"], 2)
        self.assertEqual(home.home_summary({}, "", "2026-12-30")["count"], 0)
        self.assertEqual(home.topics(cache["b"]["details"]), ["topic_br", "topic_economy"])


class Dumps49And50(unittest.TestCase):
    def test_target_priorities(self):
        out = {"2 vehicles / units with the same change": ["added heightAbove settings: SurfaceRange [-10, 25]", "applies to: Buk, Sky Sabre"],
               "US Destroyer Halsey": ["added heightAboveSurfaceRange: [60, 100000]"]}
        hl = wt.build_highlights([], {}, {}, {}, [], {}, out)
        self.assertIn("🎯 Target priorities changed (air defence): ×3 (Buk, Sky Sabre, US Destroyer Halsey)", hl)

    def test_budget_and_drones(self):
        files = [{"path": "char.vromfs.bin_u/config/warpoints.blkx", "patch": '"def_ground_kill_wp_budget": {\n-    "max_players": 14,\n+    "max_players": 0,'},
                 {"path": "x/drone_launcher.das", "patch": '+    set(init, "unit__ownsUnitId", true)'}]
        hl = wt.build_highlights(files, {}, {}, {}, [], {}, {})
        self.assertIn("💰 Ground kill SL budget, max players: 14 → 0", hl)
        for line in hl:
            for lang in ("fr", "it", "es", "de", "ru"):
                self.assertNotEqual(wt.localize_highlight(line, lang), line)


class Dump48(unittest.TestCase):
    def _hl(self, out):
        return wt.build_highlights([], {}, {}, {}, [], {}, out)

    def test_moved_arm_needs_several_aircraft(self):
        note = ["Arm: [1, 0, 0] → [-1, 0, 0]"]
        self.assertIn("✈️ Flight model: A, B, C: arm longitudinal coordinate 1 → -1", self._hl({"A, B, C": note}))
        self.assertFalse([h for h in self._hl({"A": note}) if h.startswith("✈️")])

    def test_lens_distortion_and_translations(self):
        hl = self._hl({"Game parameters (settings.blkx)": ["added config_diff_human: lensDistortions false"]})
        self.assertIn("🎥 Lens distortion disabled for infantry", hl)
        for lang in ("fr", "it", "es", "de", "ru"):
            for line in (hl[-1], "📡 Radar warning receivers: N011R added to the threat lists of aircraft ×9 (A)",
                         "✈️ Flight model: A: arm longitudinal coordinate 1 → -1"):
                done = wt.localize_highlight(line, lang)
                self.assertNotRegex(done, "Lens distortion|threat lists|arm longitudinal", lang)


class Dumps41To45(unittest.TestCase):
    def _hl(self, out):
        return wt.build_highlights([], {}, {}, {}, [], {}, out)

    def test_gear_ratios_become_a_speed_line(self):
        hl = self._hl({"MR-VP, NKL-26": ["ratio: [-10, 0, 1] → [-6, 0, 0.85857]"]})
        self.assertIn("🚙 Max speed changed (gear ratios): MR-VP, NKL-26 — forward ≈ +16.5%, reverse ≈ +66.7%", hl)

    def test_gnss_launching_disabled(self):
        out = {f"Weapon: w{i}": ["added gnss: false"] for i in range(6)}
        hl = self._hl(out)
        self.assertIn("🛰️ GNSS launching disabled: 6 weapons ({{w:w0}}, {{w:w1}}, {{w:w2}}, +3)", hl)
        hl = self._hl({"Weapon: a": ["gnss: false → true"]})
        self.assertIn("🛰️ GNSS launching enabled: {{w:a}}", hl)

    def test_visual_detection(self):
        notes = ["belowHorizonDetectionMultiplier: [1, 3.2] → [1, 2.2]", "belowHorizonDetectionMultiplier: [1, 4] → [1, 2.2]",
                 "visualDetectDistanceFor0mBboxDiagTarget: 4000 → 9000 (+125%)",
                 "visualDetectDistanceCoefficientFor1mBboxDiagTarget: 400 → 300 (-25%)"]
        line = [h for h in self._hl({"Game parameters (gameparams.blkx)": notes}) if h.startswith("👁️")][0]
        self.assertIn("base range for a 0 m target 4000 → 9000 m (+125%)", line)
        self.assertIn("range per metre of target size 400 → 300 m (-25%)", line)
        self.assertIn("below-horizon multiplier 3.2 / 4 → 2.2", line)

    def test_chaff_added_to_countermeasures(self):
        a = "gamedata/weapons/rocketGuns/countermeasure_split_launcher_jet"
        hl = self._hl({"F-16CM": [f"blk: {a}.blk → {a}_with_chaff.blk"]})
        self.assertIn("🛡️ Chaff added to the countermeasure launchers of F-16CM", hl)
        hl = self._hl({"F-16CM": [f"blk: {a}_with_chaff.blk → {a}.blk"]})
        self.assertIn("🛡️ Chaff removed from the countermeasure launchers of F-16CM", hl)
        self.assertEqual([h for h in self._hl({"X": [f"blk: {a}.blk → {a}.blk"]}) if "Chaff" in h], [])

    def test_new_decal_uses_its_text_and_is_not_repeated_as_text(self):
        out = {"New decals": ["looking_to_2027_decal"], "new regional_decals text": ['""Looking into 2027" decal"']}
        hl = self._hl(out)
        self.assertIn('🎨 New decal: "Looking into 2027" decal', hl)
        self.assertFalse([h for h in hl if h.startswith("📝")])

    def test_banner_loc_keys_are_prettified(self):
        self.assertEqual(wt._pretty_banner("#unlocks/chapter/aerosledge (2026-12-23 → 2027-01-02)"),
                         "Aerosledge (2026-12-23 → 2027-01-02)")
        self.assertEqual(wt._pretty_banner("The Snowman (2026-12-17 → 2027-01-13)"), "The Snowman (2026-12-17 → 2027-01-13)")
        hl = self._hl({"Promo banners": ["#unlocks/chapter/aerosledge (2026-12-23 → 2027-01-02)"]})
        self.assertIn("📣 New banner: Aerosledge (2026-12-23 → 2027-01-02)", hl)

    def test_mission_lines(self):
        out = {"Missions": ["static_units: 4 file(s) edited (+2542/−2542 lines) — maps: Archipelago, Northern Islands",
                            "bfd: 2 file(s) edited (+39/−39 lines) — maps: Archipelago, Northern Islands",
                            'nuclear_escalation: - "timeToLoseInstantDetection": 10.0',
                            "eastern_europe_infcon: airfield sounds disabled at 33 points"]}
        hl = self._hl(out)
        self.assertIn("🎯 Mission objects probably moved on: Archipelago, Northern Islands", hl)
        self.assertIn("🎯 Nuclear Escalation: time to lose instant detection removed (was 10 s)", hl)
        self.assertIn("🔇 Eastern Europe Infcon: airfield sounds disabled (×33)", hl)
        # an unbalanced edit is not a move
        out = {"Missions": ["static_units: 4 file(s) edited (+2542/−12 lines) — maps: Archipelago"]}
        self.assertFalse([h for h in self._hl(out) if "probably moved" in h])

    def test_ir_seekers_and_aerodynamic_centre(self):
        out = {f"Weapon: ir{i}": ["rangeBand2: 9000 → 9500 (+6%)", "gateWidth: 0.25 → 0.65 (+160%)"] for i in range(6)}
        line = [h for h in self._hl(out) if h.startswith("🚀")][0]
        self.assertIn("rangeBand2: 9000 → 9500 (+6%); gateWidth: 0.25 → 0.65 (+160%)", line)
        fm = {"F-35A": ["Arm: [3.4, 0.1, 0] → [2.7, 0.1, 0]", "Arm: [-3.5, 0.6, 0] → [-3.9, 0.6, 0]",
                        "MachMax6: 0.9 → 1.2 (+33%)", "MultMachMax6: -0.2 → -0.3 (-50%)"]}
        self.assertIn("✈️ Flight model: F-35A: wing geometry, aerodynamic centre (Mach)", self._hl(fm))

    def test_translations(self):
        for lang in ("fr", "it", "es", "de", "ru"):
            for line in ("🚙 Max speed changed (gear ratios): A — forward ≈ +16.5%, reverse ≈ +66.7%",
                         "🛰️ GNSS launching disabled: A", "👁️ Visual detection changed: base range for a 0 m target 1 → 2 m",
                         "🛡️ Chaff added to the countermeasure launchers of A", "🎨 New decal: A",
                         "🎯 Mission objects probably moved on: A", "🎯 B: time to lose instant detection removed (was 10 s)",
                         "🔇 B: airfield sounds disabled (×3)"):
                done = wt.localize_highlight(line, lang)
                self.assertNotEqual(done, line, f"{lang}: {line}")
                self.assertNotRegex(done[2:], r"\b(GNSS launching|Visual detection|countermeasure launchers|New decal|Mission objects|airfield sounds|instant detection|Max speed)\b", f"{lang}: {done}")


class MissionsAndFeatures(unittest.TestCase):
    def _hl(self, out, icon):
        return [h for h in wt.build_highlights([], {}, {}, {}, [], {}, out) if h.startswith(icon)]

    def test_submarine_missions(self):
        out = {"Missions": ['denmark_battle, dover_battle: + "spawnAtPeriscopeDepth": true',
                            'enduring_confrontation: + "variables": {}; - "is_subs_play": false']}
        self.assertIn("Denmark, Dover", self._hl(out, "🎯 Submarines spawn")[0])
        self.assertIn("Enduring Confrontation", self._hl(out, "🎯 Submarine switch")[0])

    def test_removed_targets_are_counted(self):
        out = {"Missions": [f"eastern_europe_infcon: removed target (was t{i})" for i in range(5)]
               + ["eastern_europe_infcon: added scoutRewardGraceTime: 10"]}
        self.assertIn("5 targets removed; added scoutRewardGraceTime: 10", self._hl(out, "🎯 Eastern")[0])

    def test_aircraft_features(self):
        out = {"F-35A": ["removed hasAutomaticBayDoor0 (was true)", "removed hasAutomaticBayDoor1 (was true)",
                         "hasArrestorControl: false → true"], "J-35": ["hasChutes: true → false"]}
        hl = self._hl(out, "🛩️")[0]
        self.assertIn("F-35A: automatic bay doors removed; arrestor control enabled", hl)
        self.assertIn("J-35: chutes disabled", hl)

    def test_rework_needs_several_categories(self):
        many = [f"added x_dm{i}: armorThickness {i}" for i in range(8)] + [f"resolution: {i} → {i + 1}" for i in range(8)] + ["n"] * 15
        out = {"MMPM": many, "Plain": ["armorThickness 1"] * 40}
        hl = self._hl(out, "🛠")[0]
        self.assertIn("MMPM — damage model, optics / sensors", hl)
        self.assertNotIn("Plain", hl)

    def test_self_rename_is_not_a_note(self):
        patch = '-  "variables": {\n+  "variables": {}\n'
        self.assertEqual(wt.mission_notes(patch), [])


class I18n(unittest.TestCase):
    def test_progress_and_export_strings_exist_in_every_language(self):
        strings = gui_strings()
        keys = ["p_fetch", "p_files", "p_diffs", "p_shop", "p_classify", "p_build", "p_finish",
                "hl_copy_md", "hl_copy_img", "hl_export", "hl_all_md", "hl_all_img", "hl_all_md_copied", "hl_md_copied", "hl_img_copied", "hl_img_fail",
                "net_offline", "net_timeout", "net_rate_limit", "net_auth", "net_webhook",
                "ver_notif_title", "prefs_ver_notif", "prefs_ver_notif_sub", "prefs_test", "prefs_test_sub", "prefs_test_btn", "test_ok", "test_fail", "test_nohook"]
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


class Dumps51And52(unittest.TestCase):
    def setUp(self):
        self.w = load_engine()

    def test_voice_warnings_by_category(self):
        old = {"targetTypes": {"vws_attack_sam": {"group": ["SAM"]}}}
        new = {"targetTypes": {"vws_attack_sam": {"group": ["GSR", "SAM", "J-11", "J-11 LAUNCH"]}}}
        self.assertEqual(self.w._voice_warnings(old, new), "🔊 New RWR voice warnings: attack SAM: GSR, J-11")

    def test_voice_warnings_removal_keeps_full_diff(self):
        old = {"targetTypes": {"vws_attack_sam": {"group": ["SAM", "X"]}}}
        new = {"targetTypes": {"vws_attack_sam": {"group": ["SAM", "GSR"]}}}
        self.assertEqual(self.w._voice_warnings(old, new), "")

    def test_helmet_sight_range(self):
        hl = self.w._hl_sensors_techtree({"Sensor: su_ols": ["added hmd: range1 20 km", "removed hmd: range1 25 km"]})
        self.assertIn("📡 Helmet sight range: {{s:su_ols}}: 25 → 20 km", hl)

    def test_loading_screen(self):
        files = [{"path": "mis.vromfs.bin_u/loadingbg/login_layer_x.blkx", "status": "added"},
                 {"path": "lang.vromfs.bin_u/lang/menu.csv", "patch": '+"loading_bg/login_layer_x";"Santa";"Noel"'}]
        self.assertEqual(self.w._hl_patch_facts(files), ["🖼️ New loading screen: Santa"])


class Dumps53And54(unittest.TestCase):
    def setUp(self):
        self.w = load_engine()

    def test_nctr_codes(self):
        patch = ('@@ -1 +1 @@\n     {\n-      "name": "hud/hawk",\n-      "targetType": "AN/MPQ-50"\n'
                 '+      "name": "hud/hawk_search",\n+      "targetType": "AN/MPQ-50"\n     },')
        files = [{"path": "aces.vromfs.bin_u/gamedata/sensors/esm.blkx", "patch": patch},
                 {"path": "lang.vromfs.bin_u/lang/ui.csv", "patch": '+"hud/hawk_search";"PAR";"PAR"'}]
        self.assertEqual(self.w._nctr_line(files), "📡 RWR identification codes changed: AN/MPQ-50: HAWK → PAR")

    def test_nuke_plane(self):
        patch = ('-          "country_usa": [\n-            "unitName": "a_killstreak",\n'
                 '-            "unitName": "b_killstreak",\n-          ],\n'
                 '+          "country_usa": {\n+            "unitName": "b_killstreak",\n+          },\n')
        self.assertEqual(self.w._nuke_plane_line(patch),
                         "🎯 Nuke plane given by the respawn screen fixed: {{b_killstreak}} (was {{a_killstreak}})")

    def test_nuke_loadout_and_new_loadout_names(self):
        patch = ('@@ -1 +1 @@\n       "j_10a_killstreak_1xkb1": {\n         "sum_weapons": {\n'
                 '+          "rocketguns_cn_pl8b": 2,\n           "bombguns_cn_kb1": 1\n         }\n       },')
        files = [{"path": "char.vromfs.bin_u/config/wpcost.blkx", "patch": patch}]
        self.assertEqual(self.w._nuke_loadout_lines(files),
                         ["🧰 Nuke plane loadout: {{j_10a_killstreak}}: 1× {{w:cn_kb1}} → 2× {{w:cn_pl8b}} + 1× {{w:cn_kb1}}"])
        self.assertEqual(self.w._name_new_loadouts(["🧰 New loadout: j_10a_killstreak_1xkb1"], files),
                         ["🧰 New loadout: 2× {{w:cn_pl8b}} + 1× {{w:cn_kb1}}"])

    def test_new_weapon_is_not_rebalanced(self):
        out = {"Weapon: cn_pl15": ["added timeTableCorrection: [1]"]}
        self.assertEqual(self.w._hl_weapons_rebalanced(out, {"cn_pl15"}), [])

    def test_moved_modification(self):
        hl = self.w._hl_modifications({"J-35": ["removed cn_pl10", "added cn_pl15",
                                                "added cn_pl10: reqModification cn_pl15"]})
        self.assertEqual(hl, ["🔧 J-35: modifications — added: {{m:cn_pl15}}; requirements changed: {{m:cn_pl10}}"])


if __name__ == "__main__":
    unittest.main()


class TranslateAndSearch(unittest.TestCase):
    def test_localize_highlight(self):
        en = "💰 Economy"
        self.assertEqual(wt.localize_highlight("🆕 New vehicles: X", "en"), "🆕 New vehicles: X")
        for lang in ("fr", "de", "es", "it", "ru"):
            out = wt.localize_highlight("🛠 Reworked vehicles: X", lang)
            self.assertIsInstance(out, str)
            self.assertIn("X", out)
        self.assertEqual(en, wt.localize_highlight(en, "xx"))

    def test_search_history(self):
        cache = {
            "a": {"commit": {"sha": "a", "message": "one", "date": "2026-01-01"},
                  "details": {"__highlights__": ["🆕 Leclerc S2 added"], "Sec": ["x"]}, "files": []},
            "b": {"commit": {"sha": "b", "message": "two", "date": "2026-02-01"},
                  "details": {}, "files": [{"path": "aces/leclerc.blkx", "status": "modified"}]},
            "c": {"commit": {"sha": "c", "message": "three", "date": "2026-03-01"},
                  "details": {"__highlights__": ["nothing"]}, "files": []},
        }
        hits = wt.search_history(cache, "LECLERC")
        self.assertEqual([h["sha"] for h in hits], ["b", "a"])
        self.assertEqual(wt.search_history(cache, "leclerc", exclude="b")[0]["sha"], "a")
        self.assertEqual(wt.search_history(cache, ""), [])


class Paths(unittest.TestCase):
    def test_xdg_dirs_and_migration(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            self.assertEqual(wt.CONFIG_DIR.name, "wt-datamines")
            self.assertNotIn("PixtoMonitor", str(wt.STATE_FILE))
            (t / "old").mkdir()
            (t / "old" / "a.json").write_text("{}")
            (t / "old" / "dir").mkdir()
            (t / "old" / "dir" / "x").write_text("x")
            (t / "new").mkdir()
            (t / "new" / "kept").write_text("mine")
            moves = [(t / "old" / "a.json", t / "n" / "sub" / "a.json"),
                     (t / "old" / "dir", t / "n" / "dir"),
                     (t / "old" / "missing", t / "n" / "m"),
                     (t / "old" / "a.json", t / "new" / "kept")]
            done = wt.migrate_legacy_paths(moves)
            self.assertEqual(len(done), 2)
            self.assertTrue((t / "n" / "sub" / "a.json").exists())
            self.assertTrue((t / "n" / "dir" / "x").exists())
            self.assertEqual(wt.migrate_legacy_paths(moves), [])
            self.assertEqual((t / "new" / "kept").read_text(), "mine")


class RankAndCards(unittest.TestCase):
    def test_rank_requirements_per_country(self):
        lines = ['{', '  "needBuyToOpenNextInEra": {', '    "country_usa": {',
                 '      "needBuyToOpenNextInEraShip1": 3,', '      "needBuyToOpenNextInEraShip2": 6,', '    }', '  }', '}']
        patch = ('@@ -3,5 +3,5 @@\n     "country_usa": {\n       "needBuyToOpenNextInEraShip1": 3,\n'
                 '-      "needBuyToOpenNextInEraShip2": 5,\n+      "needBuyToOpenNextInEraShip2": 6,\n     }')
        self.assertEqual(wt.rank_req_notes(patch, lines), ["USA ships tier II: 5 → 6"])
        self.assertEqual(wt.rank_req_notes(patch, None), ["? ships tier II: 5 → 6"])

    def test_new_cards(self):
        out = {"F-35A": ["wingspan: 11 → 10.8 m", "SweptAngle: 40 → 37", "OswaldsEfficiencyNumber: 0.7 → 0.65", "ClToCmByMach5: 1 → 2"],
               "T-80BV-RM": ["added ActiveProtectionSystem: rearmTime 45, model arena, reloadTime 0.3"],
               "Marder": ["added smokeScreen settings: Rad 20"], "TK-1003": ["added shipDamageControl: shipDamageControlEnabled true"],
               "Sensor: a": ["added 2 list entries: AN/APG-81; KLJ-35"], "3 sensors with the same change": ["added 2 list entries: AN/APG-81; KLJ-35"],
               "Tech tree requirements": ["USA ships tier II: 5 → 6"]}
        hl = "\n".join(wt.build_highlights([], {}, {}, {}, [], {}, out))
        for needle in ("✈️ Flight model: F-35A: wing geometry, drag / lift", "🛡️ Active protection added: T-80BV-RM (Arena)",
                       "Marder: smoke screen added", "TK-1003: damage control added",
                       "📡 Sensors: 4 sensors list AN/APG-81, KLJ-35", "🌳 Tech tree requirements"):
            self.assertIn(needle, hl)

    def test_new_vehicle_is_not_a_rework(self):
        notes = [f"added x_dm{i}: armorThickness {i}" for i in range(70)]
        hl = wt.build_highlights([], {}, {}, {}, [], {}, {"Old": list(notes), "Fresh": list(notes)}, None, None, {"Fresh"})
        text = "\n".join(hl)
        self.assertIn("Old — damage model", text)
        self.assertNotIn("Fresh", text)


class ExtractedHighlights(unittest.TestCase):
    """Tests for the _hl_* helper functions extracted from build_highlights()."""
    veh_skip = ("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar")

    def test_vehicle_systems_gearbox(self):
        out = {"MR-VP, NKL-26": ["ratio: [-10, 0, 1] → [-6, 0, 0.85857]"]}
        hl = wt._hl_vehicle_systems(out, self.veh_skip)
        self.assertIn("🚙 Max speed changed (gear ratios): MR-VP, NKL-26 — forward ≈ +16.5%, reverse ≈ +66.7%", hl)

    def test_vehicle_systems_gnss(self):
        out = {f"Weapon: w{i}": ["added gnss: false"] for i in range(6)}
        hl = wt._hl_vehicle_systems(out, self.veh_skip)
        self.assertIn("🛰️ GNSS launching disabled: 6 weapons ({{w:w0}}, {{w:w1}}, {{w:w2}}, +3)", hl)

    def test_vehicle_systems_visual_detection(self):
        out = {"Game parameters (gameparams.blkx)": ["visualDetectDistanceFor0mBboxDiagTarget: 4000 → 9000 (+125%)"]}
        hl = wt._hl_vehicle_systems(out, self.veh_skip)
        self.assertTrue(any("👁️ Visual detection changed" in h for h in hl))

    def test_vehicle_systems_chaff(self):
        a = "gamedata/weapons/rocketGuns/countermeasure_split_launcher_jet"
        out = {"F-16CM": [f"blk: {a}.blk → {a}_with_chaff.blk"]}
        hl = wt._hl_vehicle_systems(out, self.veh_skip)
        self.assertIn("🛡️ Chaff added to the countermeasure launchers of F-16CM", hl)

    def test_sensors_techtree_sensors(self):
        out = {"Sensor: a": ["added 2 list entries: AN/APG-81; KLJ-35"]}
        hl = wt._hl_sensors_techtree(out)
        self.assertTrue(any("📡 Sensors" in h for h in hl))

    def test_sensors_techtree_tech_tree(self):
        out = {"F-35A": ["rank: 3 → 5"]}
        hl = wt._hl_sensors_techtree(out)
        self.assertTrue(any("🌳 Tech tree" in h for h in hl))

    def test_loadouts_changes(self):
        out = {"F-16C": ["loadout changes — 2 loadouts changed"]}
        hl = wt._hl_loadouts(out)
        self.assertTrue(any("🧰 Loadout changes" in h for h in hl))

    def test_missions_submarines(self):
        out = {"Missions": ["air_northern: + \"spawnAtPeriscopeDepth\": true"]}
        hl = wt._hl_missions(out)
        self.assertTrue(any("Submarines spawn at periscope depth" in h for h in hl))

    def test_weapons_rebalanced(self):
        out = {"Weapon: ir1": ["rangeBand2: 9000 → 9500 (+6%)", "gateWidth: 0.25 → 0.65 (+160%)"]}
        hl = wt._hl_weapons_rebalanced(out)
        self.assertTrue(any("🚀 Weapons rebalanced" in h for h in hl))

    def test_economy(self):
        out = {"F-35A": ["economy: purchase cost (SL): 500 → 600"]}
        hl = wt._hl_economy(out)
        self.assertTrue(any("💰 Economy" in h for h in hl))

    def test_misc_features(self):
        out = {"F-16C": ["BR is no longer hidden"]}
        hl = wt._hl_misc_features(out)
        self.assertTrue(any("BR no longer hidden" in h for h in hl))

    def test_cosmetics_profile_background(self):
        out = {"New profile header texts": ['"My Profile"']}
        hl = wt._hl_cosmetics(out, [], [])
        self.assertTrue(any("New profile background" in h for h in hl))

    def test_drop_speed(self):
        out = {"Weapon preset: mine1": ["dropSpeed: 10 → 15"]}
        hl = wt._hl_drop_speed(out)
        self.assertTrue(any("Drop speed of mines / torpedoes" in h for h in hl))

    def test_gun_ammo(self):
        out = {"T-90M": ["reloadTime: 5 → 4"]}
        hl = wt._hl_gun_ammo(out)
        self.assertTrue(any("Gun / ammo changes" in h for h in hl))

    def test_new_texts(self):
        out = {"new controls texts": ['"New Control"']}
        hl = wt._hl_new_texts(out, [], [])
        self.assertTrue(any("New texts" in h for h in hl))

    def test_new_weapon_ids_added_to_aircraft(self):
        """Weapon/missile IDs (N011R) added to flight models should produce a highlight."""
        out = {"F 15e, F 15c": ["added 1 list entry: N011R"]}
        hl = wt._hl_vehicle_features(out, {}, None, ("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar"))
        self.assertTrue(any("Radar warning receivers: N011R" in h for h in hl))
        self.assertTrue(any("N011R" in h for h in hl))

    def test_new_weapon_ids_multiple_aircraft(self):
        """Multiple aircraft with the same new weapon ID are grouped."""
        out = {"F 15e": ["added 1 list entry: N011R"], "F 15c": ["added 1 list entry: N011R"], "F 16C": ["added 1 list entry: N011R"]}
        hl = wt._hl_vehicle_features(out, {}, None, ("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar"))
        weapon_hl = [h for h in hl if "Radar warning receivers: N011R" in h]
        self.assertEqual(len(weapon_hl), 1)
        self.assertIn("×3", weapon_hl[0])

    @staticmethod
    def _ph(entity):
        return "{{" + entity + "}}"

    def test_sounds_grouped_by_identical_change(self):
        lines = ["🔊 Sound changed in a.blkx: engine sound updated",
                 "🔊 Sound changed in b.blkx: engine sound updated",
                 "🔊 Sound changed in c.blkx: cannon sound updated",
                 "some other sound note"]
        self.assertEqual(wt._hl_sounds([], lines),
                         ["🔊 Sound changed in a, b: engine sound updated",
                          "🔊 Sound changed in c: cannon sound updated",
                          "some other sound note"])
        self.assertEqual(wt._hl_sounds([], []), [])

    def test_skins_single_price_and_free(self):
        patch = ('+  "us_f_16c/desert": {\n+    "costGold": 200\n'
                 '+  "us_f_16c/winter": {\n+    "costGold": 200\n'
                 '+  "de_tiger/forest": {\n+    "costGold": 0\n')
        files = [{"path": "char.vromfs.bin_u/config/skins.blkx", "patch": patch}]
        self.assertEqual(wt._hl_skins(files, self._ph),
                         ["🎨 2 new camouflages for {{us_f_16c}}: desert, winter — 200 GE each",
                          "🎨 1 new camouflage for {{de_tiger}}: forest — free"])
        self.assertEqual(wt._hl_skins([], self._ph), [])

    def test_modifications_added_and_reworked(self):
        out = {"F-16C": ["removed engine_mod: tier 2", "added engine_mod: tier 3",
                         "added radar_mod: tier 1"],
               "Weapon: x": ["added foo_mod: tier 1"]}
        self.assertEqual(wt._hl_modifications(out),
                         ["🔧 F-16C: modifications — added: {{m:radar_mod}}; "
                          "requirements changed: {{m:engine_mod}}"])
        # A single removal on its own is not highlight-worthy.
        self.assertEqual(wt._hl_modifications({"F-16C": ["removed engine_mod: tier 2"]}), [])

    def test_br_changes_and_penalties(self):
        br_rep = {"modes": {"RB": [("us_f_16c", "12.0", "12.3"), ("de_tiger", "6.0", "6.3"),
                                   ("new_veh", "1.0", "2.0")],
                            "AB": [("us_f_16c", "11.7", "12.0")]},
                  "penalties": {"us_f_16c": [("aim9_mod", None, 3)]}}
        hl = wt._hl_br_changes(br_rep, {"new_veh": {}}, self._ph)
        self.assertIn("📈 {{us_f_16c}}: RB 12.0 → 12.3, AB 11.7 → 12.0", hl)
        self.assertIn("📈 {{de_tiger}}: RB 6.0 → 6.3", hl)
        self.assertIn("📈 BR penalties: {{m:aim9_mod}} +1.0 ({{us_f_16c}})", hl)
        self.assertFalse(any("new_veh" in h for h in hl))

    def test_events_unlocks(self):
        lang_items = [("special_events.csv", "event/title", None, "Winter Event"),
                      ("special_events.csv", "event/desc", None, "description text"),
                      ("unlocks_decals.csv", "d1", None, "Snow Decal"),
                      ("unlocks_titles.csv", "t1", None, "Ace")]
        hl = wt._hl_events_unlocks(lang_items, {"Winter": ["veh1", "veh2"]},
                                   {"decal_x": "decal", "title_y": "title", "medal_z": "medal"},
                                   self._ph)
        self.assertIn("🎉 Event Winter: {{veh1}}, {{veh2}}", hl)
        self.assertIn("🎉 New event text: “Winter Event”", hl)
        self.assertIn("🎨 New decal: “Snow Decal”", hl)
        self.assertIn("🏷️ New title: “Ace”", hl)
        # Named decal/title ids are not repeated; the unnamed medal id is shown.
        self.assertIn("🏅 1 new medal unlock(s): medal_z", hl)
        self.assertFalse(any("decal_x" in h or "description text" in h for h in hl))

    def test_images_frames_decals_and_vehicle_art(self):
        files = [{"path": "gui/avatar_frames/frame_gold_1.png", "status": "added"},
                 {"path": "gui/avatar_frames/frame_gold_2.png", "status": "added"},
                 {"path": "gui/decals/snow.png", "status": "added"},
                 {"path": "gui/gameuiskin/us_f_16c_ico.svg", "status": "added"},
                 {"path": "atlases.vromfs.bin_u/units/de_tiger.png", "status": "modified"}]
        img_out = []
        hl, art = wt._hl_images(files, self._ph, img_out)
        self.assertEqual(hl, ["🖼️ New images: profile frames: gold (2 frames 1–2); "
                              "decals: 1 new image(s); vehicle art (1 file each: icon / tech tree / "
                              "statcard): {{us_f_16c}}; updated vehicle art (tech tree / statcard): "
                              "{{de_tiger}}"])
        self.assertEqual(list(art), ["us_f_16c"])
        self.assertIn("frame gold_1|gui/avatar_frames/frame_gold_1.png", img_out)
        self.assertIn("decal snow|gui/decals/snow.png", img_out)

    def test_wnames_short_and_long_lists(self):
        self.assertEqual(wt._hl_wnames(["a", "b", "a"]), "{{w:a}}, {{w:b}}")
        self.assertEqual(wt._hl_wnames(["a", "b", "c", "d", "e", "f"]),
                         "6 weapons ({{w:a}}, {{w:b}}, {{w:c}}, +3)")
        self.assertEqual(wt._hl_wnames([]), "")