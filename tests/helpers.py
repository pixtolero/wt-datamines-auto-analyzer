"""Shared helpers: import the engine without network access."""
import ast
import importlib.util
import json
import gzip
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True


def load_engine():
    spec = importlib.util.spec_from_file_location("wt_engine_under_test", ROOT / "wt_datamine_watch.py")
    wt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wt)

    def no_network(*_a, **_k):
        raise wt.requests.RequestException("network disabled in tests")
    wt.requests.get = no_network
    wt.requests.post = no_network
    wt.time.sleep = lambda _s: None
    return wt


def load_fixture(name="dump_2.62.0.21.json.gz"):
    return json.load(gzip.open(ROOT / "tests" / "fixtures" / name))


def gui_strings():
    """STRINGS of the GUI, read from the source (GTK is not needed): {lang: {key: text}}."""
    tree = ast.parse((ROOT / "wt_datamine_gui.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "STRINGS":
            return ast.literal_eval(node.value)
    raise AssertionError("STRINGS not found")


class FakeWebhook:
    """Collects what would be POSTed to Discord: (payload, [file names])."""
    class Resp:
        status_code = 204
        text = ""

    def __init__(self, wt):
        self.sent = []
        wt.requests.post = self
        wt.DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/1/x"

    def __call__(self, url, json=None, data=None, files=None, timeout=None):
        import json as _json
        payload = json if json is not None else _json.loads(data["payload_json"])
        self.sent.append((payload, [f[1][0] for f in (files or [])]))
        return self.Resp()


COMMIT = {"sha": "12e6e3d4acbb5c4218aeb4c37e52a177e99b123f", "message": "2.62.0.21",
          "url": "https://github.com/x/y/commit/12e6e3d", "author": "tester", "date": "2026-12-04T10:00:00Z"}
