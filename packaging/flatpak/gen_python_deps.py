#!/usr/bin/env python3
"""Write python-deps.json: a flatpak-builder module that installs `requests` and its dependencies from
hash-pinned pure-Python wheels found on PyPI (needs network; run before flatpak-builder)."""
import json
import sys
import urllib.request
from pathlib import Path

PACKAGES = ["requests", "urllib3", "idna", "certifi", "charset-normalizer"]


def wheel(name: str) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=60) as r:
        data = json.load(r)
    # newest release that has a pure-Python wheel (py3-none-any)
    for ver in sorted(data["releases"], key=lambda v: [int(x) if x.isdigit() else 0 for x in v.replace("-", ".").split(".")], reverse=True):
        for f in data["releases"][ver]:
            if f["packagetype"] == "bdist_wheel" and f["filename"].endswith("-py3-none-any.whl") and not f.get("yanked"):
                return {"type": "file", "url": f["url"], "sha256": f["digests"]["sha256"]}
    raise SystemExit(f"no pure-Python wheel for {name}")


sources = [wheel(n) for n in PACKAGES]
module = {
    "name": "python-deps",
    "buildsystem": "simple",
    "build-commands": ["pip3 install --verbose --exists-action=i --no-index --find-links=\"file://${PWD}\" --prefix=${FLATPAK_DEST} --no-deps *.whl"],
    "sources": sources,
}
out = Path(__file__).with_name("python-deps.json")
out.write_text(json.dumps(module, indent=2) + "\n")
print(f"wrote {out} ({len(sources)} wheels)", file=sys.stderr)
