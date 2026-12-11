#!/usr/bin/env python3
"""Put the release version and date (from CHANGELOG.md) into the AppStream metainfo before packaging.

    python3 packaging/prepare.py            # version read from wt_datamine_watch.py
    python3 packaging/prepare.py 1.5.22     # explicit version
Prints the version."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
version = sys.argv[1] if len(sys.argv) > 1 else re.search(
    r'^__version__ = "([^"]+)"', (root / "wt_datamine_watch.py").read_text(encoding="utf-8"), re.M).group(1)
m = re.search(r"^## \[%s\] - (\d{4}-\d{2}-\d{2})" % re.escape(version), (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
date = m.group(1) if m else "1970-01-01"
meta = root / "packaging" / "io.github.pixtolero.WtDataminesAutoAnalyzer.metainfo.xml"
text = meta.read_text(encoding="utf-8")
text = re.sub(r"<release [^>]*/>", f'<release version="{version}" date="{date}"/>', text, count=1)
meta.write_text(text, encoding="utf-8")
print(version)
