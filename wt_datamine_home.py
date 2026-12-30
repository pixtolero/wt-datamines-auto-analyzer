"""Data of the GUI home page, computed from the analysed commits (no GTK here, so it can be tested)."""
from __future__ import annotations

import re

# most telling first; new vehicles, BR and banners have their own blocks
_PRIORITY = ("⚠️", "🎉", "🛒", "🚂", "💰", "🚀", "✈️", "🎯", "👁️", "🛡️", "📡", "🛰️", "🔧")
_OWN_BLOCK = ("🆕", "📈", "📣")
_TOPICS = (("🆕", "topic_vehicles"), ("📈", "topic_br"), ("🚀", "topic_weapons"), ("✈️", "topic_flight"),
           ("💰", "topic_economy"), ("🎉", "topic_events"), ("📣", "topic_events"), ("📡", "topic_sensors"),
           ("🎯", "topic_missions"), ("🎨", "topic_cosmetics"), ("🏷️", "topic_cosmetics"), ("🔊", "topic_sounds"))
_BANNER_RE = re.compile(r"^(.*?) \((\d{4}-\d\d-\d\d) → (\d{4}-\d\d-\d\d)\)$")


def topics(details: dict, limit: int = 2) -> list:
    """Translation keys saying what a commit is about, most important first."""
    lines = details.get("__highlights__") or []
    found = [key for icon, key in _TOPICS if any(l.startswith(icon) for l in lines)]
    return list(dict.fromkeys(found))[:limit]


def _rank(line: str) -> int:
    return next((i for i, icon in enumerate(_PRIORITY) if line.startswith(icon)), len(_PRIORITY))


def home_summary(cache: dict, last_visit: str, today: str) -> dict:
    """cache: {sha: analysis result}; last_visit: date of the newest commit seen last time ("" the first time);
    today: YYYY-MM-DD. Commits are compared by their ISO date."""
    results = sorted((r for r in cache.values() if r.get("commit")),
                     key=lambda r: r["commit"].get("date", ""), reverse=True)
    since = [r for r in results if last_visit and r["commit"].get("date", "") > last_visit]
    is_new = bool(since)
    since = since or results[:6]

    notable = []
    for r in since:
        for line in r["details"].get("__highlights__") or []:
            if not line.startswith(_OWN_BLOCK):
                notable.append((line, r["commit"]))
    notable.sort(key=lambda x: _rank(x[0]))            # stable: newest first within one kind

    br, banners, vehicles = [], {}, []
    for r in results[:20]:
        c = r["commit"]
        for line in r["details"].get("__highlights__") or []:
            if line.startswith("📈"):
                br.append((line, c))
            elif line.startswith("📣"):
                for item in line.split(": ", 1)[-1].split("; "):
                    m = _BANNER_RE.match(item.strip())
                    if m and m.group(3) >= today and m.group(1) not in banners:
                        banners[m.group(1)] = (m.group(2), m.group(3), c)
        if r["details"].get("__new__"):
            vehicles.append(r)

    return {"is_new": is_new, "count": len(since),
            "first": since[-1]["commit"] if since else None, "last": since[0]["commit"] if since else None,
            "notable": notable[:6], "br": br[:4],
            "banners": [(n, start, end, c) for n, (start, end, c) in banners.items()][:6],
            "vehicle_results": vehicles[:4]}
