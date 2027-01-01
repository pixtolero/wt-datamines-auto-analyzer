#!/usr/bin/env python3
"""GTK4 / libadwaita front-end for wt_datamine_watch.py (put both files in the same folder).

    python3 wt_datamine_gui.py

Requires: python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (libadwaita >= 1.5 for Adw.AlertDialog), requests.
Config is the same as the CLI (DATAMINE_DISCORD_WEBHOOK_URL, GITHUB_TOKEN, DATAMINE_POLL_INTERVAL, ...),
but the sync interval and a custom Discord webhook can also be set in Preferences (saved in ~/.config/wt-datamines/config.json);
the GUI shares the CLI state file, so a commit alerted by one is not alerted again by the other.
"""
import contextlib
import json
import re
import os
import io
import sys
import platform
import shlex
import shutil
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wt_datamine_home as home
import wt_datamine_watch as wt  # noqa: E402

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402
try:
    from wt_datamine_tray import Tray  # noqa: E402
except Exception:                       # the tray icon is optional
    Tray = None

APP_ID = "io.github.pixtolero.WtDataminesAutoAnalyzer"
APP_VERSION = wt.__version__

RELEASE_NOTES = {   # shown in the About window ("What's New"); keep in sync with CHANGELOG.md
    "en": "<p>Fewer, more relevant highlights.</p><ul><li>Re-analyse a commit with one button (Ctrl+Shift+R), Ctrl+R to refresh, tooltips on commits</li><li>Home page: what changed since your last visit</li><li>Highlights translated into the interface language (Discord too)</li><li>Search the other analysed commits (history kept between sessions)</li><li>Missions, aircraft features, reworked vehicles, tech tree moves and loadout changes</li><li>Discord: send the highlights as a PNG image instead of embeds</li><li>Update check, GitHub token, notification categories</li><li>Economy summary; weapons and modifications by their in-game names</li><li>Export all the highlights as Markdown, a clipboard image or a PNG file</li></ul>",
    "fr": "<p>Des highlights moins nombreux et plus pertinents.</p><ul><li>Ré-analyser un commit avec un bouton (Ctrl+Maj+R), Ctrl+R pour actualiser, infobulles sur les commits</li><li>Page d'accueil : ce qui a changé depuis ta dernière visite</li><li>Highlights traduits dans la langue de l'interface (Discord aussi)</li><li>Recherche dans les autres commits analysés (historique conservé entre les sessions)</li><li>Missions, caractéristiques d'avions, véhicules retravaillés, arbre technologique et chargements</li><li>Discord : envoi des highlights en image PNG au lieu des embeds</li><li>Vérification des mises à jour, jeton GitHub, catégories de notification</li><li>Synthèse de l'économie ; armes et modifications avec leurs noms en jeu</li><li>Export de tous les highlights en Markdown, image dans le presse-papiers ou fichier PNG</li></ul>",
    "it": "<p>Highlight meno numerosi e più rilevanti.</p><ul><li>Rianalizza un commit con un pulsante (Ctrl+Maiusc+R), Ctrl+R per aggiornare, suggerimenti sui commit</li><li>Pagina iniziale: cosa è cambiato dalla tua ultima visita</li><li>Highlight tradotti nella lingua dell'interfaccia (anche su Discord)</li><li>Ricerca negli altri commit analizzati (cronologia conservata tra le sessioni)</li><li>Missioni, caratteristiche degli aerei, veicoli rielaborati, albero tecnologico e configurazioni</li><li>Discord: invio degli highlight come immagine PNG invece degli embed</li><li>Controllo aggiornamenti, token GitHub, categorie di notifica</li><li>Riepilogo dell'economia; armi e modifiche con i nomi del gioco</li><li>Esporta tutti gli highlight in Markdown, immagine negli appunti o file PNG</li></ul>",
    "es": "<p>Highlights menos numerosos y más relevantes.</p><ul><li>Volver a analizar un commit con un botón (Ctrl+Mayús+R), Ctrl+R para actualizar, ayudas emergentes en los commits</li><li>Página de inicio: qué ha cambiado desde tu última visita</li><li>Highlights traducidos al idioma de la interfaz (también en Discord)</li><li>Búsqueda en los demás commits analizados (historial conservado entre sesiones)</li><li>Misiones, características de aviones, vehículos reelaborados, árbol tecnológico y configuraciones</li><li>Discord: envío de los highlights como imagen PNG en lugar de embeds</li><li>Comprobación de actualizaciones, token de GitHub, categorías de notificación</li><li>Resumen de economía; armas y modificaciones con sus nombres del juego</li><li>Exporta todos los highlights como Markdown, imagen en el portapapeles o archivo PNG</li></ul>",
    "ru": "<p>Меньше хайлайтов, но важнее.</p><ul><li>Повторный анализ коммита одной кнопкой (Ctrl+Shift+R), Ctrl+R для обновления, подсказки у коммитов</li><li>Главная страница: что изменилось с вашего последнего визита</li><li>Хайлайты переведены на язык интерфейса (в Discord тоже)</li><li>Поиск по другим проанализированным коммитам (история сохраняется между сеансами)</li><li>Миссии, особенности самолётов, переработанная техника, дерево исследований и наборы вооружения</li><li>Discord: отправка хайлайтов картинкой PNG вместо эмбедов</li><li>Проверка обновлений, токен GitHub, категории уведомлений</li><li>Сводка по экономике; вооружение и модификации с игровыми названиями</li><li>Экспорт всех хайлайтов в Markdown, изображением в буфер или файлом PNG</li></ul>",
    "de": "<p>Weniger, aber relevantere Highlights.</p><ul><li>Commit per Knopfdruck neu analysieren (Strg+Umschalt+R), Strg+R zum Aktualisieren, Tooltips bei Commits</li><li>Startseite: was sich seit deinem letzten Besuch geändert hat</li><li>Highlights in der Sprache der Oberfläche (auch auf Discord)</li><li>Suche in den anderen analysierten Commits (Verlauf bleibt zwischen Sitzungen erhalten)</li><li>Missionen, Flugzeugmerkmale, überarbeitete Fahrzeuge, Technologiebaum und Beladungen</li><li>Discord: Highlights als PNG-Bild statt Embeds senden</li><li>Update-Prüfung, GitHub-Token, Benachrichtigungskategorien</li><li>Wirtschaftsübersicht; Waffen und Modifikationen mit Spielnamen</li><li>Alle Highlights als Markdown, Zwischenablage-Bild oder PNG-Datei exportieren</li></ul>",
}
APP_URL = "https://github.com/pixtolero/wt-datamines-auto-analyzer"
START_HIDDEN = False          # set by --background: start without showing the window
LIST_DEPTH = 40


# --------------------------------------------------------------------------- #
# Backend (runs in worker threads, never touches widgets)                     #
# --------------------------------------------------------------------------- #

def _quiet(fn, *a, **kw):
    """The CLI helpers print coloured text; keep it out of the terminal."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


GUI_IMAGE_RE = re.compile(r"\.(png|jpe?g|webp|gif|avif|svg)$", re.I)
GUI_MAX_IMAGES = int(os.getenv("DATAMINE_GUI_MAX_IMAGES", "48"))


def highlight_images(details: dict) -> list:
    """[(label, path)] of the pictures that belong to the highlights (new vehicle art, frames, decals)."""
    return [tuple(e.split("|", 1)) for e in details.get("__images__", []) if "|" in e]


def image_paths(files: list, skip=()) -> list:
    """Added/modified image files of the commit (best-priority first, capped)."""
    out = [f["path"] for f in files
           if f.get("status") != "removed" and GUI_IMAGE_RE.search(f["path"]) and f["path"] not in skip]
    out.sort(key=lambda p: (0 if wt.PRIORITY_IMAGE_RE.search(p) else 1, p))
    return out[:GUI_MAX_IMAGES]


def fetch_images(sha: str, paths: list) -> list:
    """Download (cached in PICS_DIR/<sha8>/) and return the local files that exist."""
    _quiet(wt.download_images, sha, paths)
    root = wt.PICS_DIR / sha[:8]
    return [root / p for p in paths if (root / p).is_file()]


LIVE_REPO = "gszabi99/War-Thunder-Live-Version"
LIVE_BRANCH = "master"


def fetch_versions() -> dict:
    """Current game versions: dev (datamine `version`), WiP live and regular live (live-version repo).
    A value is None when its file could not be downloaded."""
    import requests
    sources = {
        "dev": f"https://raw.githubusercontent.com/{wt.REPO}/{wt.BRANCH}/version",
        "wip": f"https://raw.githubusercontent.com/{LIVE_REPO}/{LIVE_BRANCH}/version_wip",
        "reg": f"https://raw.githubusercontent.com/{LIVE_REPO}/{LIVE_BRANCH}/version_reg",
    }
    out = {}
    for key, url in sources.items():
        try:
            r = requests.get(url, headers=wt.HEADERS, timeout=15)
            txt = r.text.strip() if r.status_code == 200 else ""
            out[key] = txt if re.fullmatch(r"\d+(\.\d+){2,3}", txt) else None
        except requests.RequestException:
            out[key] = None
    return out


def net_error_text() -> str:
    """Human text of the engine's last network problem ("" when everything is fine)."""
    err = wt.LAST_NET_ERROR
    return tr(err[0], **err[1]) if err else ""


def analyze(sha: str, commit: dict | None = None, on_progress=None) -> dict | None:
    """Same pipeline as the CLI: files -> categories + detailed notes.
    on_progress(fraction, text) is called from this (worker) thread."""
    wt.set_progress(on_progress)
    wt.progress(0.0, "p_fetch")
    data = _quiet(wt.fetch_commit_full, sha)
    files, truncated, parent_sha = wt.commit_files(data)
    if files is None:
        return None
    c = data["commit"]
    commit = commit or {
        "sha": data["sha"],
        "message": (c.get("message") or "").splitlines()[0][:200] if c.get("message") else "",
        "author": (c.get("author") or {}).get("name", "unknown"),
        "date": (c.get("author") or {}).get("date", ""),
        "url": data.get("html_url", ""),
    }
    wt.progress(0.12, "p_shop")
    shop = _quiet(wt.build_shop_details, files, parent_sha, commit["sha"])
    wt.progress(0.18, "p_classify")
    found = wt.normalize_categories(wt.classify_changes(files))
    details = _quiet(wt.detail_notes, files, commit["sha"], parent_sha=parent_sha)
    version_only = bool(files) and all(f["path"] == "version" for f in files)
    wt.progress(0.96, "p_finish")
    images = image_paths(files, skip={p for _, p in highlight_images(details)})
    return {
        "images": images,
        "commit": commit, "files": files, "truncated": truncated, "shop": shop,
        "found": found, "details": details, "version_line": wt.version_line_from(files),
        "version_only": version_only, "interesting": bool(found or details),
        "markdown": wt.format_detail_markdown(details, wt.version_line_from(files), full=True) if details else "",
    }


def send_discord(res: dict) -> bool:
    """Send a Discord alert for a datamine result and return whether it was sent."""
    if not wt.DISCORD_WEBHOOK_URL:
        return False
    commit = res["commit"]
    _, vehicles, big_deals = _quiet(wt.render_alert, commit, res["found"], res["shop"])
    return bool(_quiet(wt.send_discord_alert, commit, res["found"], vehicles, big_deals,
                       res["truncated"], wt.collect_attachments(commit["sha"]),
                       res["shop"], res["details"]))


# --------------------------------------------------------------------------- #
# UI                                                                          #
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# i18n + settings                                                             #
# --------------------------------------------------------------------------- #

wt.migrate_legacy_paths()                 # settings, state and cache of the old layouts move to the XDG folders
CONFIG_FILE = wt.CONFIG_DIR / "config.json"
HISTORY_FILE = wt.CACHE_DIR / "history.json"
NOTIFY_CAT_ORDER = ("vehicles", "br", "images", "economy", "weapons", "sounds", "texts", "other")
LANGS = [("en", "English"), ("fr", "Français"), ("it", "Italiano"), ("es", "Español"), ("ru", "Русский"), ("de", "Deutsch")]
from i18n_gui import STRINGS



def load_config() -> dict:
    """Load the saved GUI configuration, returning an empty dict on failure."""
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    """Write the GUI configuration with private file permissions."""
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        os.chmod(CONFIG_FILE, 0o600)          # may hold a Discord webhook URL (a secret)
    except OSError:
        pass


_lang = load_config().get("lang", "en")
if _lang not in STRINGS:
    _lang = "en"
wt.UI_LANG = _lang

# Settings saved by the GUI win over the environment (the CLI keeps using the environment)
ENV_WEBHOOK = wt.DISCORD_WEBHOOK_URL
WEBHOOK_RE = re.compile(r"^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/[\w-]+/?$")
_bg_enabled = bool(load_config().get("background", True))
AUTOSTART_FILE = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{APP_ID}.desktop"


def launch_command() -> str:
    """How to start this app again (installed launcher, else this very script)."""
    exe = shutil.which("wt-datamines-auto-analyzer")
    return shlex.quote(exe) if exe else f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))}"


def set_autostart(on: bool) -> bool:
    """Enable or disable the desktop autostart entry and return success."""
    try:
        if on:
            AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART_FILE.write_text(
                "[Desktop Entry]\nType=Application\nName=WT Datamines Auto Analyzer\n"
                "Comment=Watches the War Thunder datamine in the background\n"
                f"Exec={launch_command()} --background\nIcon={APP_ID}\nTerminal=false\n"
                "X-GNOME-Autostart-enabled=true\n", encoding="utf-8")
        else:
            AUTOSTART_FILE.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def refresh_autostart() -> bool:
    """Repairs an autostart entry whose launcher no longer exists (e.g. moved from install.sh to a package)."""
    try:
        if not AUTOSTART_FILE.exists():
            return False
        m = re.search(r"(?m)^Exec=(.+?)\s+--background\s*$", AUTOSTART_FILE.read_text(encoding="utf-8"))
        if not m:
            return False
        cmd = shlex.split(m.group(1))
        if cmd and Path(cmd[0]).exists():
            return False
        return set_autostart(True)
    except (OSError, ValueError):
        return False


refresh_autostart()


_cfg0 = load_config()
if _cfg0.get("discord_highlights_only") is True:
    wt.DISCORD_HIGHLIGHTS_ONLY = True
if isinstance(_cfg0.get("github_token"), str) and _cfg0["github_token"].strip():
    wt.apply_token(_cfg0["github_token"])
if isinstance(_cfg0.get("discord_webhook"), str) and WEBHOOK_RE.match(_cfg0["discord_webhook"].strip()):
    wt.DISCORD_WEBHOOK_URL = _cfg0["discord_webhook"].strip()
if isinstance(_cfg0.get("poll_interval"), int) and 60 <= _cfg0["poll_interval"] <= 86400:
    wt.POLL_INTERVAL = _cfg0["poll_interval"]


def tr(key: str, **kw) -> str:
    s = STRINGS.get(_lang, STRINGS["en"]).get(key) or STRINGS["en"].get(key, key)
    return s.format(**kw) if kw else s


CSS = b"""
.chip { font-size: 0.75em; font-weight: 700; padding: 1px 8px; border-radius: 6px;
        background: alpha(@accent_bg_color, 0.18); color: @accent_color; }
.chip.dim { background: alpha(@window_fg_color, 0.1); color: alpha(@window_fg_color, 0.7); }
.chip.new { background: alpha(@success_bg_color, 0.30); color: @success_color; }
.highlight { background: alpha(@accent_bg_color, 0.12); }
.hl-card { padding: 8px 14px; border-radius: 12px; background: alpha(@window_fg_color, 0.05); }
.hl-icon { font-size: 1.4em; }
.hl-head { font-size: 1em; font-weight: 700; }
.hl-item { font-size: 0.95em; }
.newveh { border-left: 4px solid @success_color; }
.hl-new { border-left: 4px solid @success_color; }
.hl-br { border-left: 4px solid @warning_color; }
.hl-event { border-left: 4px solid @accent_color; }
.hl-art { border-left: 4px solid @purple_3; }
.hl-img { border-left: 4px solid @blue_3; }
.hl-pre { border-left: 4px solid @yellow_4; background: alpha(@yellow_4, 0.16); }
.hl-snd { border-left: 4px solid @orange_3; }
.hl-misc { border-left: 4px solid alpha(@window_fg_color, 0.35); }
.sec-card { padding: 4px 0 10px 0; }
.sec-title { font-size: 1.15em; font-weight: 700; }
.kchip { font-size: 0.75em; font-weight: 800; padding: 2px 10px; border-radius: 999px; }
.k-param { background: alpha(@blue_3, 0.28); color: @blue_2; }
.k-weapon { background: alpha(@orange_3, 0.28); color: @orange_2; }
.k-mission { background: alpha(@brown_3, 0.30); color: @brown_1; }
.k-text { background: alpha(@purple_3, 0.28); color: @purple_2; }
.k-event { background: alpha(@yellow_4, 0.30); color: @yellow_5; }
.k-art { background: alpha(@red_3, 0.25); color: @red_2; }
.k-code { background: alpha(@window_fg_color, 0.12); color: alpha(@window_fg_color, 0.8); }
.k-inf { background: alpha(@brown_2, 0.28); color: @brown_1; }
.k-shop { background: alpha(@yellow_5, 0.28); color: @yellow_5; }
.k-veh { background: alpha(@green_4, 0.28); color: @green_5; }
.ntag { font-family: monospace; font-weight: 800; min-width: 1.2em; padding: 0 6px; border-radius: 6px; }
.ntag-add { background: alpha(@success_color, 0.22); color: @success_color; }
.ntag-del { background: alpha(@error_color, 0.22); color: @error_color; }
.ntag-chg { background: alpha(@warning_color, 0.22); color: @warning_color; }
.note-row { padding: 6px 12px; }
.pager button { min-width: 72px; }
.sha { font-family: monospace; }
"""


def parse_new_vehicles(lines: list) -> list:
    """`__new__` notes (markdown-ish lines) -> [(name, [facts])]."""
    out: list = []
    for ln in lines or []:
        m = re.match(r"^ {2}- \*\*(.+?)\*\*:?\s*$", ln)
        if m:
            out.append((m.group(1), []))
            continue
        m = re.match(r"^ {4}- (.+)$", ln)
        if m and out:
            out[-1][1].append(m.group(1))
    return out


HL_CLASSES = (("🆕", "hl-new"), ("📈", "hl-br"), ("🎉", "hl-event"), ("🎨", "hl-art"), ("🏷", "hl-art"),
              ("🏅", "hl-art"), ("🎁", "hl-art"), ("🏆", "hl-art"), ("🖼", "hl-img"), ("🔊", "hl-snd"), ("🛒", "hl-pre"), ("🚂", "hl-new"), ("🧩", "hl-new"), ("🚀", "hl-snd"), ("🧰", "hl-pre"), ("🌳", "hl-br"), ("🎯", "hl-event"), ("🛩️", "hl-snd"), ("🛠", "hl-pre"), ("🏠", "hl-event"), ("🔫", "hl-snd"), ("📝", "hl-event"), ("💰", "hl-pre"), ("🔧", "hl-pre"), ("🪖", "hl-new"))


def hl_class(line: str) -> str:
    return next((c for icon, c in HL_CLASSES if line.startswith(icon)), "hl-misc")


def hl_summary(details: dict) -> str:
    """Compact badge for the commit list: 🆕 new vehicles, 📈 BR changes, ★ events / decals / titles / frames…"""
    lines = details.get("__highlights__")
    if lines is None:                                   # result built without highlights
        n = len(parse_new_vehicles(details.get("__new__")))
        return f"🆕{n}" if n else ""
    new = sum(1 for l in lines if l.startswith("🆕"))
    br = sum(1 for l in lines if l.startswith("📈"))
    pre = sum(1 for l in lines if l.startswith("🛒") and "PRE-ORDER" in l)
    other = sum(1 for l in lines if l.startswith(("🎉", "🎨", "🏷", "🏅", "🎁", "🏆", "🔊", "🚂", "🧩", "🪖")))
    return " ".join(x for x in (f"🆕{new}" if new else "", f"📈{br}" if br else "", f"🛒{pre}" if pre else "", f"★{other}" if other else "") if x)


_SPLIT_COMMA = re.compile(r",\s+(?![^()]*\))")          # commas that are not inside parentheses


def hl_parts(line: str):
    """Split a highlight line ("🆕 Name (country): tier 5, BR 9.0 — note") into
    (icon, headline, [detail items]) so it can be shown as a title plus a bullet list."""
    line = wt.localize_highlight(line, _lang)
    icon, _, rest = line.partition(" ")
    if not rest:
        return "•", line, []
    extra = ""
    if " — " in rest:
        rest, extra = rest.split(" — ", 1)
    head, sep, tail = rest.partition(": ")
    if not sep:
        head, tail = rest, ""
    items = []
    if tail:
        items = [x.strip() for x in tail.split("; ")] if "; " in tail else [x.strip() for x in _SPLIT_COMMA.split(tail)]
    if extra:
        items.append(extra.strip())
    return icon, head.strip(), [i for i in items if i]


def hl_markdown(line: str) -> str:
    """One highlight as Markdown (title line + bullet list)."""
    icon, head, items = hl_parts(line)
    return f"{icon} **{head}**" + "".join(f"\n- {i}" for i in items)


def widget_texture(w: Gtk.Widget):
    """Render a widget (with an opaque background, so it pastes well) to a Gdk.Texture."""
    from gi.repository import Graphene
    width, height = w.get_width(), w.get_height()
    paintable = Gtk.WidgetPaintable.new(w)
    snap = Gtk.Snapshot()
    bg = Gdk.RGBA()
    bg.parse("#242424" if Adw.StyleManager.get_default().get_dark() else "#fafafa")
    rect = Graphene.Rect().init(0, 0, width, height)
    snap.append_color(bg, rect)
    paintable.snapshot(snap, width, height)
    node = snap.to_node()
    return w.get_native().get_renderer().render_texture(node, rect)


HL_COLORS = {"hl-new": "#2ec27e", "hl-br": "#e5a50a", "hl-event": "#3584e4", "hl-art": "#9141ac",
             "hl-img": "#62a0ea", "hl-pre": "#f5c211", "hl-snd": "#ff7800"}


def lines_texture(widget: Gtk.Widget, lines: list, cols: int = 0):
    """Draw the highlight cards ourselves (Pango text + GSK nodes) instead of snapshotting the live
    widgets, which came out empty on some setups. Several columns when there are many cards."""
    from gi.repository import Graphene, Gsk, Pango
    dark = Adw.StyleManager.get_default().get_dark()
    def rgba(h, a=1.0):
        c = Gdk.RGBA()
        c.parse(h)
        c.alpha = a
        return c
    fg, bg = rgba("#ffffff" if dark else "#1e1e1e"), rgba("#242424" if dark else "#fafafa")
    card_bg = rgba("#ffffff" if dark else "#000000", 0.07)
    n, gap, pad, colw = len(lines), 12, 14, 640
    cols = cols or (1 if n <= 8 else 2 if n <= 24 else 3 if n <= 80 else 4)

    def layout(text, bold=False, width=0):
        lo = widget.create_pango_layout("")
        lo.set_markup(("<b>%s</b>" if bold else "%s") % GLib.markup_escape_text(text), -1)
        if width:
            lo.set_width(width * Pango.SCALE)
            lo.set_wrap(Pango.WrapMode.WORD_CHAR)
        return lo

    cards = []
    for line in lines:
        icon, head, items = hl_parts(line)
        hd = layout(f"{icon}  {head}", True, colw - 2 * pad - 4)
        its = [layout("•  " + i, False, colw - 2 * pad - 4 - 26) for i in items]
        h = pad + hd.get_pixel_size()[1] + sum(l.get_pixel_size()[1] + 3 for l in its) + pad
        cards.append((hd, its, h, rgba(HL_COLORS.get(hl_class(line), "#62a0ea"))))
    col_h, place = [0] * cols, []
    for hd, its, h, acc in cards:
        i = col_h.index(min(col_h))
        place.append((i, col_h[i], hd, its, h, acc))
        col_h[i] += h + gap
    width, height = cols * colw + (cols + 1) * gap, max(col_h) + gap
    snap = Gtk.Snapshot()
    rect = Graphene.Rect().init(0, 0, width, height)
    snap.append_color(bg, rect)
    for i, y, hd, its, h, acc in place:
        x0, y0 = gap + i * (colw + gap), gap + y
        card_rect = Graphene.Rect().init(x0, y0, colw, h)
        rr = Gsk.RoundedRect()
        rr.init_from_rect(card_rect, 12)
        snap.push_rounded_clip(rr)
        snap.append_color(card_bg, card_rect)
        snap.append_color(acc, Graphene.Rect().init(x0, y0, 4, h))
        snap.pop()
        ty = y0 + pad
        for lo, dx in [(hd, 0)] + [(l, 26) for l in its]:
            snap.save()
            snap.translate(Graphene.Point().init(x0 + 4 + pad + dx, ty))
            snap.append_layout(lo, fg)
            snap.restore()
            ty += lo.get_pixel_size()[1] + (0 if lo is hd else 3)
    node = snap.to_node()
    if node is None:
        raise RuntimeError("empty render node")
    return widget.get_native().get_renderer().render_texture(node, rect)


DISCORD_IMG_MAX_H = 1600      # px: taller pictures get cropped in the chat and become unreadable


def discord_pngs(lines: list) -> list:
    """PNG bytes of the highlight cards for the Discord webhook: one column, split into several images
    of at most DISCORD_IMG_MAX_H pixels each. Rendering needs the GTK main thread, so a worker thread asks it and waits."""
    win = APP_WINDOW[0] if APP_WINDOW else None
    if win is None:
        raise RuntimeError("no window to render with")

    def render():
        out = []

        def part(ls):                       # halve a chunk until its picture is short enough to read in Discord
            tex = lines_texture(win, ls, cols=1)
            if tex.get_height() > DISCORD_IMG_MAX_H and len(ls) > 1:
                mid = len(ls) // 2
                part(ls[:mid])
                part(ls[mid:])
            else:
                out.append(bytes(tex.save_to_png_bytes().get_data()))
        for i in range(0, len(lines), 12):
            part(lines[i:i + 12])
        return out

    if threading.current_thread() is threading.main_thread():
        return render()
    box, done = {}, threading.Event()

    def run():
        try:
            box["r"] = render()
        except Exception as e:
            box["e"] = e
        done.set()
        return False
    GLib.idle_add(run)
    if not done.wait(30):
        raise RuntimeError("rendering timed out")
    if "e" in box:
        raise box["e"]
    return box["r"]


APP_WINDOW: list = []
wt.DISCORD_RENDERER = discord_pngs
wt.DISCORD_AS_IMAGE = load_config().get("discord_as_image") is True
wt.DISCORD_ATTACH_IMAGES = load_config().get("discord_attach_images") is not False     # on unless switched off


def put_image(win, texture) -> str:
    """Put a texture on the clipboard as image/png (plus the texture itself). If the clipboard refuses it,
    save a PNG in the Pictures folder instead. Returns "clip" or the saved file path."""
    import traceback
    try:
        png = texture.save_to_png_bytes()
        win.get_clipboard().set_content(Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_bytes("image/png", png),
            Gdk.ContentProvider.new_for_value(texture)]))
        return "clip"
    except Exception:
        traceback.print_exc()
    try:
        win.get_clipboard().set_texture(texture)
        return "clip"
    except Exception:
        traceback.print_exc()
    d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or os.path.expanduser("~")
    path = os.path.join(d, f"wt-highlights-{int(time.time())}.png")
    if not texture.save_to_png(path):
        raise RuntimeError("could not save the PNG")
    return path


def cards_sheet_texture(cards: list):
    """All the given cards on one image (several columns when there are many), on an opaque background."""
    from gi.repository import Graphene
    n, gap = len(cards), 12
    cols = 1 if n <= 8 else 2 if n <= 24 else 3 if n <= 80 else 4
    sizes = [(c.get_width(), c.get_height()) for c in cards]
    cw = max(w for w, _ in sizes)
    col_h, place = [0] * cols, []
    for c, (w, h) in zip(cards, sizes):
        i = col_h.index(min(col_h))
        place.append((c, i, col_h[i], w, h))
        col_h[i] += h + gap
    width, height = cols * cw + (cols + 1) * gap, max(col_h) + gap
    snap = Gtk.Snapshot()
    bg = Gdk.RGBA()
    bg.parse("#242424" if Adw.StyleManager.get_default().get_dark() else "#fafafa")
    rect = Graphene.Rect().init(0, 0, width, height)
    snap.append_color(bg, rect)
    for c, i, y, w, h in place:
        snap.save()
        snap.translate(Graphene.Point().init(gap + i * (cw + gap), gap + y))
        Gtk.WidgetPaintable.new(c).snapshot(snap, w, h)
        snap.restore()
    return cards[0].get_native().get_renderer().render_texture(snap.to_node(), rect)


def hl_card(line: str, actions=None) -> Gtk.Widget:
    """actions = (copy_markdown(line), copy_image(card)) callbacks: adds a small copy menu to the card."""
    icon, head, items = hl_parts(line)
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    card.add_css_class("hl-card")
    card.add_css_class(hl_class(line))
    top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    ic = Gtk.Label(label=icon, valign=Gtk.Align.START)
    ic.add_css_class("hl-icon")
    top.append(ic)
    title = Gtk.Label(label=head, xalign=0, hexpand=True, wrap=True, wrap_mode=2, selectable=True,
                      valign=Gtk.Align.CENTER)
    title.add_css_class("hl-head")
    top.append(title)
    if actions:
        pop = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for key, cb, arg in (("hl_copy_md", actions[0], line), ("hl_copy_img", actions[1], card)):
            b = Gtk.Button(label=tr(key))
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, cb=cb, arg=arg, pop=pop: (pop.popdown(), cb(arg)))
            menu.append(b)
        pop.set_child(menu)
        mb = Gtk.MenuButton(icon_name="edit-copy-symbolic", popover=pop, valign=Gtk.Align.START, tooltip_text=tr("copy_tip"))
        mb.add_css_class("flat")
        mb.add_css_class("circular")
        top.append(mb)
    card.append(top)
    if items:
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_start=40)
        for it in items:
            lbl = Gtk.Label(label="•  " + it, xalign=0, wrap=True, wrap_mode=2, selectable=True)
            lbl.add_css_class("hl-item")
            lst.append(lbl)
        card.append(lst)
    return card


SECTION_KINDS = (                       # (title test, chip label, css class)
    (lambda t: t.startswith("Game parameters"), "PARAMS", "k-param"),
    (lambda t: t.startswith(("Weapon", "Weapons")), "WEAPON", "k-weapon"),
    (lambda t: t.startswith("Mission"), "MISSION", "k-mission"),
    (lambda t: t.startswith(("Localization", "new ")) or " text" in t[:40], "TEXTS", "k-text"),
    (lambda t: t.startswith(("Promo", "Event", "Events")), "EVENT", "k-event"),
    (lambda t: t.startswith(("New decals", "Decals", "Cosmetics", "Skins", "New skins")), "COSMETIC", "k-art"),
    (lambda t: t.startswith(("Game code", "UI")), "CODE", "k-code"),
    (lambda t: t.startswith("Infantry"), "INFANTRY", "k-inf"),
    (lambda t: t.startswith(("Shop", "Marketplace")), "SHOP", "k-shop"),
)


def section_kind(title: str):
    t = title.strip()
    for test, label, css in SECTION_KINDS:
        if test(t):
            return label, css
    return "VEHICLE", "k-veh"


_NOTE_ADD = re.compile(r"^(added|new)\b", re.I)
_NOTE_DEL = re.compile(r"^(removed|deleted)\b", re.I)


def note_tag(note: str):
    """('+' | '−' | '≠' | '', css) for the coloured tag at the start of a note."""
    if _NOTE_ADD.match(note):
        return "+", "ntag-add"
    if _NOTE_DEL.match(note):
        return "−", "ntag-del"
    if " → " in note:
        return "≠", "ntag-chg"
    return "", ""


def hilite(text: str, query: str) -> str:
    """Pango markup of `text` with every occurrence of `query` highlighted (case-insensitive)."""
    esc = GLib.markup_escape_text
    if not query:
        return esc(text)
    parts = re.split("(" + re.escape(query) + ")", text, flags=re.I)
    return "".join(f'<span background="#f6d32d" foreground="#241f31">{esc(x)}</span>' if i % 2 else esc(x)
                   for i, x in enumerate(parts))


def note_markup(note: str, query: str = "") -> str:
    """Pango markup: the changed key in bold, the rest as is (or the search hits highlighted)."""
    if query:
        return hilite(note, query)
    esc = GLib.markup_escape_text
    m = re.match(r"^(added|removed)\s+([^:(]+?)((?::|\s\().*)?$", note)
    if m:
        return f"{esc(m.group(1))} <b>{esc(m.group(2))}</b>{esc(m.group(3) or '')}"
    m = re.match(r"^([^:→]{1,60}): (.+ → .+)$", note)
    if m:
        return f"<b>{esc(m.group(1))}</b>: {esc(m.group(2))}"
    return esc(note)


def note_row(note: str, query: str = "") -> Gtk.ListBoxRow:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    box.add_css_class("note-row")
    sign, css = note_tag(note)
    tag = Gtk.Label(label=sign or "·", valign=Gtk.Align.START, xalign=0.5)
    tag.add_css_class("ntag")
    if css:
        tag.add_css_class(css)
    else:
        tag.add_css_class("dim-label")
    box.append(tag)
    lbl = Gtk.Label(xalign=0, hexpand=True, wrap=True, wrap_mode=2, selectable=True)
    lbl.set_markup(note_markup(note, query))
    box.append(lbl)
    return Gtk.ListBoxRow(child=box, activatable=False, selectable=False)


def section_widget(title: str, notes: list, limit: int, query: str = "") -> Gtk.Widget:
    """One analysis section: coloured category chip + bold title, then its notes in a boxed list.
    Notes beyond `limit` are folded behind a 'show N more' row (nothing is dropped)."""
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    card.add_css_class("sec-card")
    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    label, css = section_kind(title)
    chip = Gtk.Label(label=label, valign=Gtk.Align.CENTER)
    chip.add_css_class("kchip")
    chip.add_css_class(css)
    head.append(chip)
    t = Gtk.Label(xalign=0, hexpand=True, wrap=True, wrap_mode=2, selectable=True)
    t.set_markup(hilite(title.strip(), query))
    t.add_css_class("sec-title")
    head.append(t)
    card.append(head)
    lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    lb.add_css_class("boxed-list")
    for n in notes[:limit]:
        lb.append(note_row(str(n), query))
    rest = notes[limit:]
    if rest:
        more = Adw.ActionRow(title=tr("show_more", n=len(rest)), activatable=True)
        more.add_css_class("dim-label")
        more.add_prefix(Gtk.Image.new_from_icon_name("view-more-symbolic"))

        def expand(_row):
            lb.remove(more)
            for n in rest:
                lb.append(note_row(str(n), query))
        more.connect("activated", expand)
        lb.append(more)
    card.append(lb)
    return card


NOTE_FOLD = 300      # a section with more notes than this folds the rest behind one "Show N more" row (nothing is dropped)

NOTIFY_MODES = ["off", "vehicles", "notable", "all"]
_notify_mode = load_config().get("notify_mode", "notable")
if _notify_mode not in NOTIFY_MODES:
    _notify_mode = "notable"


def enabled_categories():
    """None = every category; else the set the person ticked in Preferences."""
    cats = load_config().get("notify_categories")
    return set(cats) if isinstance(cats, list) else None


def should_notify(res: dict) -> bool:
    """Return whether the notification mode and categories allow an alert for res."""
    if _notify_mode == "off":
        return False
    if not wt.matches_categories(res["details"], enabled_categories()):
        return False
    if _notify_mode == "all":
        return True
    if _notify_mode == "vehicles":
        return bool(parse_new_vehicles(res["details"].get("__new__")))
    return bool(res["interesting"] and not res["version_only"])


def commit_tooltip(commit: dict, res: dict | None = None, limit: int = 4) -> str:
    """Hover text of a commit in the list: version, author, date, then its first highlights."""
    date = commit.get("date", "")[:16].replace("T", " ")
    lines = [commit.get("message") or commit["sha"][:7],
             " · ".join(x for x in (commit["sha"][:7], commit.get("author"), date and date + " UTC") if x)]
    hl = (res or {}).get("details", {}).get("__highlights__") or []
    if hl:
        lines.append("")
        for line in hl[:limit]:
            text = wt.localize_highlight(line, _lang)
            lines.append(text if len(text) <= 100 else text[:99].rstrip() + "…")
        if len(hl) > limit:
            lines.append(f"+{len(hl) - limit}")
    return "\n".join(lines)


class CommitRow(Adw.ActionRow):
    def __init__(self, commit: dict):
        super().__init__(activatable=True)
        self.commit = commit
        self.result = None
        self.set_title(GLib.markup_escape_text(commit["message"] or commit["sha"][:7]))
        self.set_subtitle(f"{commit['sha'][:7]} · {commit['date'][:10]}")
        self.chip = Gtk.Label(valign=Gtk.Align.CENTER, visible=False)
        self.chip.add_css_class("chip")
        self.new_chip = Gtk.Label(valign=Gtk.Align.CENTER, visible=False)
        self.new_chip.add_css_class("chip")
        self.new_chip.add_css_class("new")
        self.add_suffix(self.new_chip)
        self.add_suffix(self.chip)
        self.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.set_tooltip_text(commit_tooltip(commit))

    def set_result(self, res: dict | None):
        self.result = res
        if not res:
            return
        self.set_tooltip_text(commit_tooltip(self.commit, res))
        label = hl_summary(res["details"])
        self.new_chip.set_visible(bool(label))
        if label:
            self.new_chip.set_label(label)
        self.chip.remove_css_class("dim")
        if res["version_only"]:
            self.chip.set_label(tr("chip_version"))
            self.chip.add_css_class("dim")
        elif res["interesting"]:
            n = len(res["found"]) + len([k for k in res["details"] if not k.startswith("__")])
            about = home.topics(res["details"])
            self.chip.set_label(" · ".join(tr(k) for k in about) if about
                                else tr("chip_sections_1" if n == 1 else "chip_sections_n", n=n))
            self.chip.remove_css_class("dim")
        else:
            self.chip.set_label(tr("chip_nothing"))
            self.chip.add_css_class("dim")
        self.chip.set_visible(True)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=tr("app_title"), default_width=1100, default_height=720)
        APP_WINDOW[:] = [self]
        self.rows: dict[str, CommitRow] = {}
        self.order: list = []              # commits, newest first (to rebuild the list on a language change)
        self.cache: dict[str, dict] = wt.history_load(HISTORY_FILE)   # analysed commits survive restarts
        self.current: dict | None = None
        self.running = True
        self.hide_empty = False
        self._reanalysing: set = set()
        self.state = wt.load_state()
        self.last_poll = None
        self.lock = threading.Lock()

        self._groups: list = []
        self._home_groups: list = []
        self._home_asked: set = set()
        cfg = load_config()
        self._last_visit = cfg.get("home_last_visit", "")     # as it was when this session started
        self.versions: dict = {}
        self.connect("close-request", self._on_close_request)
        self._build_ui()
        self.refresh_list()
        self.refresh_versions()
        self._tick_id = None
        self._arm_timer()
        GLib.timeout_add_seconds(1, self._update_status)

    def _build_ui(self):
        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.split = Adw.NavigationSplitView(min_sidebar_width=300, max_sidebar_width=420, sidebar_width_fraction=0.32)
        self.toasts.set_child(self.split)
        self.split.set_sidebar(self._build_sidebar())
        self.split.set_content(self._build_content())
        self.set_title(tr("app_title"))

    def _on_close_request(self, *_):
        app = self.get_application()
        if _bg_enabled:                       # keep watching (and notifying) without a window
            app.hide_to_background()
            return True
        app.unhold_bg()
        return False

    def rebuild_for_language(self):
        """Rebuild every widget with the new language, keeping the commits, results and selection."""
        sel = self.current["commit"]["sha"] if self.current else None
        self.rows = {}
        self._groups = []
        self._build_ui()
        for c in reversed(self.order):          # prepend() => newest ends up on top
            row = CommitRow(c)
            if c["sha"] in self.cache:
                row.set_result(self.cache[c["sha"]])
            self.rows[c["sha"]] = row
            self.listbox.prepend(row)
        self.filter_row.set_active(self.hide_empty)
        self.run_btn.set_active(self.running)
        if sel and sel in self.cache:
            res = self.cache[sel]
            c = res["commit"]
            self.title.set_title(c["message"] or c["sha"][:7])
            self.title.set_subtitle(f"{c['sha'][:7]} · {c['author']} · {c['date'][:10]}")
            if sel in self.rows:
                self.listbox.select_row(self.rows[sel])
            self._render(res)
        else:
            self.show_home(switch=False)
        self._update_status()

    # ---- sidebar ------------------------------------------------------- #
    def _build_sidebar(self):
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=tr("commits"), subtitle=wt.REPO))

        self.run_btn = Gtk.ToggleButton(icon_name="media-playback-pause-symbolic", active=True,
                                        tooltip_text=tr("pause_tip"))
        self.run_btn.connect("toggled", self._on_run_toggled)
        header.pack_start(self.run_btn)

        menu = Gio.Menu()
        menu.append(tr("menu_prefs"), "app.preferences")
        menu.append(tr("menu_background"), "app.background")
        menu.append(tr("menu_about"), "app.about")
        menu.append(tr("menu_quit"), "app.quit")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text=tr("menu_tip")))

        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("refresh_tip"))
        refresh.connect("clicked", lambda *_: self.poll_now())
        header.pack_end(refresh)

        analyse = Gtk.Button(icon_name="system-search-symbolic", tooltip_text=tr("analyse_tip"))
        analyse.connect("clicked", self._on_analyse_clicked)
        header.pack_end(analyse)
        view.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # one small label per version in a FlowBox: wraps cleanly on a narrow sidebar and never clips the glyphs
        self.versions_label = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                                          min_children_per_line=1, max_children_per_line=3,
                                          row_spacing=2, column_spacing=14, halign=Gtk.Align.START,
                                          margin_start=8, margin_end=14, margin_top=10, margin_bottom=4,
                                          tooltip_text=tr("v_tip"))
        box.append(self.versions_label)
        self._update_versions()
        self.filter_row = Adw.SwitchRow(title=tr("hide_empty"), subtitle=tr("hide_empty_sub"))
        self.filter_row.connect("notify::active", self._on_filter)
        flt = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, margin_start=12, margin_end=12, margin_top=8, margin_bottom=4)
        flt.add_css_class("boxed-list")
        flt.append(self.filter_row)
        box.append(flt)

        home_btn = Gtk.Button(child=Adw.ButtonContent(icon_name="go-home-symbolic", label=tr("home")),
                              margin_start=12, margin_end=12, margin_top=4)
        home_btn.connect("clicked", lambda *_: self.show_home())
        box.append(home_btn)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.set_filter_func(self._filter_func)
        self.listbox.connect("row-selected", self._on_row_selected)
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.listbox)
        box.append(scroller)

        self.status = Gtk.Label(xalign=0, margin_start=14, margin_end=14, margin_top=6, margin_bottom=8, wrap=True)
        self.status.add_css_class("dim-label")
        self.status.add_css_class("caption")
        box.append(self.status)
        view.set_content(box)
        return Adw.NavigationPage(title=tr("commits"), child=view)

    # ---- content ------------------------------------------------------- #
    def _build_content(self):
        view = Adw.ToolbarView()
        self.content_header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title=tr("pick_commit"), subtitle="")
        self.content_header.set_title_widget(self.title)

        self.discord_btn = Gtk.Button(label=tr("discord"), tooltip_text=tr("discord_tip"), sensitive=False)
        self.discord_btn.add_css_class("suggested-action")
        self.discord_btn.connect("clicked", self._on_discord)
        self.copy_btn = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text=tr("copy_tip"), sensitive=False)
        self.copy_btn.connect("clicked", self._on_copy)
        self.open_btn = Gtk.Button(icon_name="web-browser-symbolic", tooltip_text=tr("open_tip"), sensitive=False)
        self.open_btn.connect("clicked", self._on_open)
        self.content_header.pack_end(self.discord_btn)
        self.content_header.pack_end(self.copy_btn)
        self.content_header.pack_end(self.open_btn)
        self.reanalyse_btn = Gtk.Button(icon_name="emblem-synchronizing-symbolic", tooltip_text=tr("reanalyse_tip"),
                                        sensitive=False)
        self.reanalyse_btn.connect("clicked", lambda *_: self.reanalyse())
        self.content_header.pack_end(self.reanalyse_btn)
        self._query = ""
        self.search_btn = Gtk.ToggleButton(icon_name="system-search-symbolic", tooltip_text=tr("search_tip"))
        self.content_header.pack_start(self.search_btn)
        view.add_top_bar(self.content_header)
        self.search_entry = Gtk.SearchEntry(placeholder_text=tr("search_placeholder"), hexpand=True)
        self.searchbar = Gtk.SearchBar()
        self.searchbar.set_child(self.search_entry)
        self.searchbar.connect_entry(self.search_entry)
        self.search_btn.bind_property("active", self.searchbar, "search-mode-enabled",
                                      GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.searchbar.connect("notify::search-mode-enabled", self._on_search_mode)
        view.add_top_bar(self.searchbar)
        for name, cb in (("search", self._focus_search), ("refresh", self.poll_now), ("reanalyse", self.reanalyse)):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_, cb=cb: cb())
            self.add_action(act)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.empty = Adw.StatusPage(icon_name="folder-saved-search-symbolic", title=tr("empty_title"),
                                    description=tr("empty_desc"))
        self.stack.add_named(self.empty, "empty")
        self.spinner = Adw.StatusPage(title=tr("loading"))
        self.pbar = Gtk.ProgressBar(show_text=True, width_request=320, halign=Gtk.Align.CENTER)
        self.spinner.set_child(self.pbar)
        self.stack.add_named(self.spinner, "loading")
        self.page = Adw.PreferencesPage()
        self.stack.add_named(self.page, "detail")
        self.home_page = Adw.PreferencesPage()
        self.stack.add_named(self.home_page, "home")
        self._home_groups = []
        view.set_content(self.stack)
        return Adw.NavigationPage(title=tr("pick_commit"), child=view)

    # ---- list management ----------------------------------------------- #
    def refresh_list(self):
        self._toast(tr("loading_list"))
        def work():
            commits = _quiet(wt.fetch_recent_commits, LIST_DEPTH)
            GLib.idle_add(self._fill_list, commits)
        threading.Thread(target=work, daemon=True).start()

    def _fill_list(self, commits):
        if commits is None:
            self._toast(tr("list_fail"))
            return
        known = set(self.rows)
        for c in reversed(commits):
            if c["sha"] in known:
                continue
            row = CommitRow(c)
            if c["sha"] in self.cache:
                row.set_result(self.cache[c["sha"]])
            self.rows[c["sha"]] = row
            self.order.insert(0, c)
            self.listbox.prepend(row)
        self._add_history_rows()
        self.last_poll = time.time()
        if self.stack.get_visible_child_name() in (None, "empty"):
            self.show_home(switch=False)
        self._home_fill(commits)

    def _save_history(self):
        snap = dict(self.cache)
        threading.Thread(target=wt.history_save, args=(HISTORY_FILE, snap), daemon=True).start()

    def _add_history_rows(self):
        """Commits analysed in an earlier session, older than the listed ones: reopen them without downloading."""
        old = [r["commit"] for r in self.cache.values() if r["commit"]["sha"] not in self.rows]
        for c in sorted(old, key=lambda c: c.get("date", ""), reverse=True):
            row = CommitRow(c)
            row.set_result(self.cache[c["sha"]])
            self.rows[c["sha"]] = row
            self.order.append(c)
            self.listbox.append(row)

    def refresh_versions(self):
        if not getattr(self, "_update_checked", False):
            self._update_checked = True
            self._check_update()

        def work():
            GLib.idle_add(self._set_versions, fetch_versions())
        threading.Thread(target=work, daemon=True).start()

    def _set_versions(self, versions):
        # keep the last known value when a download failed this time
        self.versions = {k: v or self.versions.get(k) for k, v in versions.items()}
        self._check_version_changes()
        self._update_versions()
        self._refresh_home()

    def _check_version_changes(self):
        """Notify when dev / WiP live / Regular live moved since the last run (stored in the config)."""
        cfg = load_config()
        old = cfg.get("last_versions") or {}
        changes = wt.version_changes(old, self.versions)
        known = {**old, **{k: v for k, v in self.versions.items() if v}}
        if known != old:
            cfg["last_versions"] = known
            save_config(cfg)
        if not changes or not cfg.get("notify_versions", True) or _notify_mode == "off":
            return
        body = "\n".join(f"{tr('v_' + k)}: {o} → {n}" for k, o, n in changes)
        self.get_application().send("versions", tr("ver_notif_title"), body)
        live = [c for c in changes if c[0] in ("wip", "reg")]
        if live and wt.DISCORD_WEBHOOK_URL:
            labels = {k: tr("v_" + k) for k in wt.VERSION_KEYS}
            threading.Thread(target=lambda: _quiet(wt.send_discord_versions, live, labels), daemon=True).start()

    def _update_versions(self):
        esc = GLib.markup_escape_text
        child = self.versions_label.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.versions_label.remove(child)
            child = nxt
        for k, short in (("v_dev", "dev"), ("v_wip", "wip"), ("v_reg", "reg")):
            lbl = Gtk.Label(use_markup=True, xalign=0, selectable=True,
                            label=f"{esc(tr(k))} <b>{esc(self.versions.get(short) or '?')}</b>")
            lbl.add_css_class("caption")
            self.versions_label.append(lbl)

    def _filter_func(self, row):
        if not self.hide_empty or row.result is None:
            return True
        return row.result["interesting"] and not row.result["version_only"]

    def _on_filter(self, row, _):
        self.hide_empty = row.get_active()
        self.listbox.invalidate_filter()

    def _on_row_selected(self, _lb, row):
        if row is None:
            return
        self.show_commit(row.commit)
        self.split.set_show_content(True)

    # ---- home page ------------------------------------------------------ #
    def show_home(self, switch: bool = True):
        self.current = None
        self.listbox.unselect_all()
        self.title.set_title(tr("home"))
        self.title.set_subtitle("")
        for b in (self.discord_btn, self.copy_btn, self.open_btn, self.reanalyse_btn):
            b.set_sensitive(False)
        self.stack.set_visible_child_name("home")
        self._refresh_home()
        if switch:
            self.split.set_show_content(True)

    def _home_fill(self, commits):
        """Analyse the newest commits (3 at most) so the home page has something to say, and remember the visit."""
        if not commits:
            return
        cfg = load_config()
        cfg["home_last_visit"] = max(c.get("date", "") for c in commits)
        save_config(cfg)
        todo = [c for c in commits[:3] if c["sha"] not in self.cache and c["sha"] not in self._home_asked]
        self._home_asked.update(c["sha"] for c in todo)
        if not todo:
            return

        def work():
            for c in todo:
                res = analyze(c["sha"], c)
                if res is None:
                    break
                GLib.idle_add(self._cache_result, c["sha"], res)
        threading.Thread(target=work, daemon=True).start()

    def _home_group(self, title: str, description: str = ""):
        g = Adw.PreferencesGroup(title=GLib.markup_escape_text(title),
                                 description=GLib.markup_escape_text(description))
        self.home_page.add(g)
        self._home_groups.append(g)
        return g

    def _home_row(self, text: str, commit: dict | None = None, subtitle: str = ""):
        r = Adw.ActionRow(title=GLib.markup_escape_text(text), subtitle=GLib.markup_escape_text(subtitle))
        r.set_title_lines(3)
        if commit:
            r.set_activatable(True)
            r.add_suffix(Gtk.Label(label=commit["message"] or commit["sha"][:7], css_classes=["dim-label"]))
            r.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            r.connect("activated", lambda *_a, c=commit: self._open_from_home(c))
        return r

    def _open_from_home(self, commit: dict):
        row = self.rows.get(commit["sha"])
        if row:
            self.listbox.select_row(row)
        else:
            self.show_commit(commit)

    def _dismiss_news(self, _btn):
        cfg = load_config()
        cfg["seen_version"] = APP_VERSION
        save_config(cfg)
        self._refresh_home()

    def _refresh_home(self):
        if not hasattr(self, "home_page"):
            return
        for g in self._home_groups:
            self.home_page.remove(g)
        self._home_groups = []
        data = home.home_summary(self.cache, self._last_visit, time.strftime("%Y-%m-%d"))
        line_text = lambda l: wt.localize_highlight(l, _lang)

        if load_config().get("seen_version") != APP_VERSION:
            g = self._home_group(tr("home_news", v=APP_VERSION))
            r = self._home_row(tr("home_news_text"))
            r.set_title_lines(0)
            r.add_css_class("highlight")
            close = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
            close.connect("clicked", self._dismiss_news)
            r.add_suffix(close)
            g.add(r)

        if not data["count"]:
            self._home_group(tr("home_since"), tr("home_nothing"))
        else:
            span = tr("home_range", n=data["count"], a=data["first"]["message"], b=data["last"]["message"])
            g = self._home_group(tr("home_since" if data["is_new"] else "home_recent"), span)
            for line, c in data["notable"]:
                g.add(self._home_row(line_text(line), c))

        if data["vehicle_results"]:
            g = self._home_group(tr("home_vehicles"))
            shown = 0
            for res in data["vehicle_results"]:
                for name, facts in parse_new_vehicles(res["details"].get("__new__")):
                    if shown == 8:
                        break
                    g.add(self._home_row(name, res["commit"], " · ".join(f.replace("BR: ", "BR ") for f in facts[:3])))
                    shown += 1
        for key, items in (("home_br", data["br"]),):
            if items:
                g = self._home_group(tr(key))
                for line, c in items:
                    g.add(self._home_row(line_text(line), c))
        if data["banners"]:
            g = self._home_group(tr("home_events"))
            for name, start, end, c in data["banners"]:
                g.add(self._home_row(name, c, f"{start} → {end}"))

        g = self._home_group(tr("home_status"))
        for key, short in (("v_dev", "dev"), ("v_wip", "wip"), ("v_reg", "reg")):
            r = Adw.ActionRow(title=GLib.markup_escape_text(tr(key)))
            r.add_suffix(Gtk.Label(label=self.versions.get(short) or "?", selectable=True))
            g.add(r)
        g.add(self._home_row(tr("watch_on") if self.running else tr("watch_off"), None,
                             tr("disc_on") if wt.DISCORD_WEBHOOK_URL else tr("disc_off")))
        about = Adw.ActionRow(title=GLib.markup_escape_text(tr("home_version", v=APP_VERSION)), activatable=True,
                              action_name="app.about")
        about.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        g.add(about)

    # ---- showing a commit ---------------------------------------------- #
    def show_commit(self, commit: dict):
        sha = commit["sha"]
        self.title.set_title(commit["message"] or sha[:7])
        self.title.set_subtitle(f"{sha[:7]} · {commit['author']} · {commit['date'][:10]}")
        if sha in self.cache:
            self._render(self.cache[sha])
            return
        self._loading(sha)
        def work():
            res = analyze(sha, commit, lambda f, k, kw: GLib.idle_add(self._set_progress, sha, f, k, kw))
            GLib.idle_add(self._analysed, sha, res)
        threading.Thread(target=work, daemon=True).start()

    def reanalyse(self):
        """Analyse the shown commit again (after an update of the app, more can be detected). The cached
        result is kept if it fails; nothing is sent to Discord."""
        if not self.current or self.stack.get_visible_child_name() != "detail":
            return
        commit = self.current["commit"]
        sha = commit["sha"]
        if sha in self._reanalysing:
            return
        self._reanalysing.add(sha)
        self._loading(sha)
        def work():
            res = None
            try:
                res = analyze(sha, commit, lambda f, k, kw: GLib.idle_add(self._set_progress, sha, f, k, kw))
            finally:
                GLib.idle_add(self._reanalysed, sha, res)
        threading.Thread(target=work, daemon=True).start()

    def _reanalysed(self, sha, res):
        self._reanalysing.discard(sha)
        waiting = self.stack.get_visible_child_name() == "loading" and self._loading_sha == sha
        if res is None:
            self._toast(net_error_text() or tr("analysis_fail"))
            if waiting:
                self._render(self.cache.get(sha) or self.current)
            return
        self._cache_result(sha, res)
        self._toast(tr("reanalysed"))
        if waiting:
            self._render(res)
        elif self.current and self.current["commit"]["sha"] == sha:
            if self.stack.get_visible_child_name() == "detail":
                self._render(res)

    def _loading(self, sha):
        self._loading_sha = sha
        self.reanalyse_btn.set_sensitive(False)
        self.pbar.set_fraction(0.0)
        self.pbar.set_text(tr("loading"))
        self.stack.set_visible_child_name("loading")

    def _set_progress(self, sha, frac, key, kw):
        if getattr(self, "_loading_sha", None) == sha:          # ignore other commits' background analyses
            self.pbar.set_fraction(frac)
            self.pbar.set_text(f"{tr(key, **kw) if key else tr('loading')} · {int(frac * 100)} %")
        return False

    def _analysed(self, sha, res):
        if res is None:
            self._toast(tr("analysis_fail"))
            self.stack.set_visible_child_name("empty")
            return
        self.cache[sha] = res
        self._save_history()
        row = self.rows.get(sha)
        if row:
            row.set_result(res)
            self.listbox.invalidate_filter()
        if self.stack.get_visible_child_name() == "home":
            self._refresh_home()
            return
        sel = self.listbox.get_selected_row()
        if (sel and sel.commit["sha"] == sha) or (self.current and self.current["commit"]["sha"] == sha) or sel is None:
            self._render(res)

    def _render(self, res: dict):
        self.current = res
        self.stack.set_visible_child_name("detail")
        self._hl_cards, self._sections_render = [], None
        for g in list(getattr(self, "_groups", [])):
            self.page.remove(g)
        self._groups = []
        self._files_group = self._other_group = None
        if res["version_only"]:
            g = Adw.PreferencesGroup(title=tr("g_version"))
            g.add(Adw.ActionRow(title=tr("version_only_title"),
                                subtitle=res["version_line"] or tr("version_only_sub")))
            self._add_group(g)
        else:
            hl = self._highlights(res)
            if hl:
                self._add_group(hl)
            if highlight_images(res["details"]):
                self._hl_gallery(res)
            if res["found"]:
                g = Adw.PreferencesGroup(title=tr("g_files"))
                for cat, entries in res["found"].items():
                    r = Adw.ActionRow(title=GLib.markup_escape_text(str(cat)), subtitle=tr("n_files", n=len(entries)))
                    r.set_title_lines(1)
                    g.add(r)
                self._add_group(g)
            secs = []                         # ordinary sections, shown paginated below
            for subj, notes in sorted(res["details"].items(), key=lambda kv: {"__new__": 0, "__revert__": 1, "__br__": 2}.get(kv[0], 3)):
                if subj in ("__highlights__", "__images__"):
                    continue                      # shown as the "Highlights" group at the top
                if not subj.startswith("__"):
                    secs.append((subj, notes))
                    continue
                title = {"__new__": tr("g_new"), "__br__": tr("g_br"), "__revert__": tr("g_revert")}.get(subj, subj)
                g = Adw.PreferencesGroup(title=GLib.markup_escape_text(title))
                if subj == "__new__" and self._fill_new_vehicles(g, notes):
                    self._add_group(g)
                    continue
                for n in notes:
                    r = Adw.ActionRow(title=GLib.markup_escape_text(str(n)))
                    r.set_title_lines(0)
                    r.set_selectable(True)
                    g.add(r)
                self._add_group(g)
            if secs:
                self._add_group(self._sections_group(secs))
            self._apply_search()                     # a filter typed earlier still applies
            if not res["found"] and not res["details"]:
                g = Adw.PreferencesGroup()
                g.add(Adw.ActionRow(title=tr("nothing_title"),
                                    subtitle=tr("nothing_sub", n=len(res["files"]))))
                self._add_group(g)
        if res.get("images"):
            self._load_images(res)
        has = res["interesting"]
        self.discord_btn.set_sensitive(has and bool(wt.DISCORD_WEBHOOK_URL))
        self.discord_btn.set_tooltip_text(tr("discord_tip") if wt.DISCORD_WEBHOOK_URL else tr("discord_nohook"))
        self.copy_btn.set_sensitive(bool(res["markdown"]))
        self.open_btn.set_sensitive(bool(res["commit"].get("url")))
        self.reanalyse_btn.set_sensitive(res["commit"]["sha"] not in self._reanalysing)
        self.stack.set_visible_child_name("detail")

    PART_SIZE = 40                                   # sections per "Part n" tab

    def _sections_group(self, secs: list):
        """All the sections of a commit, PART_SIZE at a time: Part 1, Part 2, … (built on demand, so a
        2000-section update stays fast and nothing is cut). `render(query)` filters them (search)."""
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        pager_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        info = Gtk.Label(xalign=0, wrap=True)
        info.add_css_class("dim-label")
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for w in (pager_box, info, body):
            outer.append(w)
        st = {"parts": [], "lst": secs, "q": "", "notes": 0}
        size = self.PART_SIZE

        def clear(box):
            child = box.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                box.remove(child)
                child = nxt

        def rng(i):
            first = i * size
            return tr("sections_range", a=first + 1, b=first + len(st["parts"][i]), n=len(st["lst"]))

        def show(i):
            clear(body)
            q = st["q"]
            info.set_label((tr("search_results", n=st["notes"], m=len(st["lst"])) + (" · " + rng(i) if len(st["parts"]) > 1 else ""))
                           if q else rng(i))
            for subj, notes in st["parts"][i]:
                body.append(section_widget(subj, notes, len(notes) if q else NOTE_FOLD, q))

        def render(query: str = ""):
            q = query.strip()
            lst, hits = secs, 0
            if q:
                fq, lst = q.casefold(), []
                for subj, notes in secs:
                    if fq in subj.casefold():
                        lst.append((subj, notes))
                        hits += len(notes)
                    else:
                        m = [x for x in notes if fq in str(x).casefold()]
                        if m:
                            lst.append((subj, m))
                            hits += len(m)
            st.update(q=q, lst=lst, notes=hits, parts=[lst[i:i + size] for i in range(0, len(lst), size)])
            clear(pager_box)
            clear(body)
            if not lst:
                info.set_label(tr("search_none") if q else "")
                return
            if len(st["parts"]) > 1:
                flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, row_spacing=6,
                                   column_spacing=6, min_children_per_line=2, max_children_per_line=12)
                flow.add_css_class("pager")
                lead = None
                for i in range(len(st["parts"])):
                    btn = Gtk.ToggleButton(label=tr("part", n=i + 1))
                    if lead is None:
                        lead = btn
                    else:
                        btn.set_group(lead)
                    btn.set_tooltip_text(rng(i))
                    btn.connect("toggled", lambda b_, idx=i: b_.get_active() and show(idx))
                    flow.append(btn)
                pager_box.append(flow)
                lead.set_active(True)                # also renders part 1
            else:
                show(0)

        self._sections_render = render
        render("")
        g = Adw.PreferencesGroup()
        g.add(outer)
        return g

    # ---- search in the displayed commit ---------------------------------------------------------
    def _focus_search(self):
        self.search_btn.set_active(True)
        self.search_entry.grab_focus()

    def _on_search_changed(self, entry):
        self._query = entry.get_text()
        self._apply_search()

    def _on_search_mode(self, bar, _param):
        if not bar.get_search_mode():
            self.search_entry.set_text("")           # closing the bar clears the filter

    def _apply_search(self):
        q = getattr(self, "_query", "").strip()
        for line, card in getattr(self, "_hl_cards", []):
            card.set_visible(not q or q.casefold() in line.casefold())
        render = getattr(self, "_sections_render", None)
        if render:
            render(q)
        self._files_hits(q)
        self._other_hits(q)

    def _other_hits(self, q: str):
        """Other analysed commits (kept between sessions) that match the query; click to open one."""
        old = getattr(self, "_other_group", None)
        if old is not None:
            self.page.remove(old)
            if old in self._groups:
                self._groups.remove(old)
            self._other_group = None
        if len(q) < 3:
            return
        cur = self.current["commit"]["sha"] if self.current else None
        hits = wt.search_history(self.cache, q, exclude=cur)
        if not hits:
            return
        g = Adw.PreferencesGroup(title=tr("search_other", n=len(hits)))
        for h in hits:
            r = Adw.ActionRow(title=GLib.markup_escape_text(h["title"]),
                              subtitle=hilite(" · ".join(h["snippets"]), q))
            r.set_title_lines(1)
            r.set_subtitle_lines(3)
            r.set_activatable(True)
            r.add_suffix(Gtk.Label(label=h["date"][:10], css_classes=["dim-label"]))
            r.connect("activated", lambda _r, s=h["sha"]: self._open_commit(s))
            g.add(r)
        self._other_group = g
        self._add_group(g)

    def _open_commit(self, sha: str):
        row = self.rows.get(sha)
        if row:
            self.search_entry.set_text("")
            self.listbox.select_row(row)

    def _files_hits(self, q: str):
        """The analysis only describes what it could diff; a name such as "leclerc" may only occur in the
        PATHS of changed files, so list those too (status and size of the change)."""
        old = getattr(self, "_files_group", None)
        if old is not None:
            self.page.remove(old)
            if old in self._groups:
                self._groups.remove(old)
            self._files_group = None
        if not q or not self.current:
            return
        fq = q.casefold()
        hits = [f for f in self.current["files"] if fq in f["path"].casefold()]
        if not hits:
            return
        g = Adw.PreferencesGroup(title=tr("search_files", n=len(hits)))
        sym = {"added": "+", "removed": "−", "modified": "≠", "renamed": "→"}
        for f in hits[:200]:
            name = f["path"].rsplit("/", 1)[-1]
            r = Adw.ActionRow(title=hilite(name, q), subtitle=GLib.markup_escape_text(f["path"]))
            r.set_title_lines(0)
            r.set_subtitle_lines(0)
            r.set_selectable(True)
            ch = f"{sym.get(f['status'], '?')} {f.get('changes') or 0}"
            c = Gtk.Label(label=ch, valign=Gtk.Align.CENTER)
            c.add_css_class("chip")
            r.add_suffix(c)
            g.add(r)
        self._files_group = g
        self._add_group(g)

    def _highlights(self, res):
        d = res["details"]
        if d.get("__highlights__"):                       # computed by the analysis engine
            g = Adw.PreferencesGroup(title=tr("g_highlights"))
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            for line in d["__highlights__"]:
                card = hl_card(line, (self._copy_hl_md, self._copy_hl_img))
                self._hl_cards.append((line, card))
                box.append(card)
            g.add(box)
            pop = Gtk.Popover()
            menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            for key, cb in (("hl_all_md", self._copy_all_md), ("hl_all_img", self._copy_all_img), ("hl_all_png", self._save_all_png)):
                b = Gtk.Button(label=tr(key))
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, cb=cb, pop=pop: (pop.popdown(), cb()))
                menu.append(b)
            pop.set_child(menu)
            exp = Gtk.MenuButton(label=tr("hl_export"), popover=pop, valign=Gtk.Align.CENTER)
            exp.add_css_class("flat")
            g.set_header_suffix(exp)
            return g
        rows = []
        veh = parse_new_vehicles(d.get("__new__"))
        if veh:
            names = ", ".join(v[0] for v in veh[:6]) + (f" +{len(veh) - 6}" if len(veh) > 6 else "")
            rows.append(("🆕", tr("hl_new", n=len(veh), names=names)))
        if "__revert__" in d:
            rows.append(("⚠️", tr("g_revert")))
        if "__br__" in d:
            rows.append(("📈", tr("hl_br")))
        if not rows:
            return None
        g = Adw.PreferencesGroup(title=tr("g_highlights"))
        for icon, text in rows:
            r = Adw.ActionRow(title=GLib.markup_escape_text(f"{icon}  {text}"))
            r.set_title_lines(0)
            r.add_css_class("highlight")
            g.add(r)
        return g

    def _fill_new_vehicles(self, g, notes) -> bool:
        veh = parse_new_vehicles(notes)
        if not veh:
            return False
        for name, facts in veh:
            chips = [f for f in facts if re.match(r"^(tier |BR: )", f)]
            rest = [f for f in facts if f not in chips]
            r = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle=GLib.markup_escape_text(" · ".join(rest)))
            r.add_css_class("newveh")
            r.add_prefix(Gtk.Image.new_from_icon_name("starred-symbolic"))
            for f in chips:
                c = Gtk.Label(label=f.replace("BR: ", "BR "), valign=Gtk.Align.CENTER)
                c.add_css_class("chip")
                r.add_suffix(c)
            g.add(r)
        return True

    def select_commit(self, sha: str):
        row = self.rows.get(sha)
        if row:
            self.listbox.select_row(row)

    def _image_card(self, f, sha: str, caption: str = "", size=(170, 130)):
        pic = Gtk.Picture.new_for_filename(str(f))
        pic.set_can_shrink(True)
        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        pic.set_size_request(*size)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("card")
        box.append(pic)
        lbl = Gtk.Label(label=caption or f.name, ellipsize=3, max_width_chars=26, xalign=0.5)
        lbl.add_css_class("caption")
        lbl.set_tooltip_text(str(f.relative_to(wt.PICS_DIR / sha[:8])))
        box.append(lbl)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a, ff=f: Gtk.FileLauncher.new(Gio.File.new_for_path(str(ff))).launch(self, None, None, None))
        box.add_controller(click)
        return box

    def _hl_gallery(self, res):
        """The pictures that go with the highlights (art of the new vehicles, frames, decals), larger."""
        sha = res["commit"]["sha"]
        items = highlight_images(res["details"])
        g = Adw.PreferencesGroup(title=tr("g_hl_images", n=len(items)))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           min_children_per_line=2, max_children_per_line=4,
                           row_spacing=10, column_spacing=10)
        spinner_row = Adw.ActionRow(title=tr("img_loading"))
        g.add(spinner_row)
        g.add(flow)
        self._add_group(g)
        paths = [p for _, p in items]

        def work():
            GLib.idle_add(done, fetch_images(sha, paths))

        def done(files):
            g.remove(spinner_row)
            if self.current is not res:
                return False
            by_path = {str(f.relative_to(wt.PICS_DIR / sha[:8])): f for f in files}
            for label, path in items:
                if path in by_path:
                    flow.append(self._image_card(by_path[path], sha, label, size=(240, 170)))
            if not flow.get_first_child():
                g.add(Adw.ActionRow(title=tr("img_none")))
            return False

        threading.Thread(target=work, daemon=True).start()

    def _load_images(self, res):
        sha = res["commit"]["sha"]
        g = Adw.PreferencesGroup(title=tr("g_images", n=len(res["images"])))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           min_children_per_line=2, max_children_per_line=6,
                           row_spacing=8, column_spacing=8)
        spinner_row = Adw.ActionRow(title=tr("img_loading"))
        g.add(spinner_row)
        g.add(flow)
        self._add_group(g)

        def work():
            files = fetch_images(sha, res["images"])
            GLib.idle_add(done, files)

        def done(files):
            g.remove(spinner_row)
            if self.current is not res:
                return False
            if not files:
                g.add(Adw.ActionRow(title=tr("img_none")))
                return False
            for f in files:
                flow.append(self._image_card(f, sha))
            return False

        threading.Thread(target=work, daemon=True).start()

    def _add_group(self, g):
        self.page.add(g)
        self._groups.append(g)

    # ---- actions ------------------------------------------------------- #
    def _on_copy(self, *_):
        if self.current and self.current["markdown"]:
            self.get_clipboard().set(self.current["markdown"])
            self._toast(tr("md_copied"))

    def _copy_hl_md(self, line: str):
        self.get_clipboard().set(hl_markdown(line))
        self._toast(tr("hl_md_copied"))

    def _shown_highlights(self):
        """(line, card) of the highlights currently visible (the search may hide some)."""
        return [(l, c) for l, c in self._hl_cards if c.get_visible() and c.get_width() > 0]

    def _copy_all_md(self):
        shown = self._shown_highlights()
        if not shown:
            return
        title = (self.current or {}).get("commit", {}).get("message", "")
        self.get_clipboard().set(f"## Datamine highlights — {title}\n\n" + "\n\n".join(hl_markdown(l) for l, _ in shown))
        self._toast(tr("hl_all_md_copied"))

    def _save_all_png(self):
        shown = self._shown_highlights()
        if not shown:
            return
        try:
            tex = lines_texture(self, [l for l, _ in shown])
            print(f"image export: {tex.get_width()}x{tex.get_height()}", file=sys.stderr)
        except Exception as e:
            import traceback; traceback.print_exc()
            self._toast(f"{tr('hl_img_fail')} ({e})")
            return
        dlg = Gtk.FileDialog()
        dlg.set_initial_name("wt-highlights.png")

        def done(d, res):
            try:
                f = d.save_finish(res)
            except GLib.Error:
                return                                   # cancelled
            if tex.save_to_png(f.get_path()):
                self._toast(f.get_path())
            else:
                self._toast(tr("hl_img_fail"))
        dlg.save(self, None, done)

    def _copy_all_img(self):
        shown = self._shown_highlights()
        if not shown:
            return
        try:
            tex = lines_texture(self, [l for l, _ in shown])
            print(f"image export: {tex.get_width()}x{tex.get_height()}", file=sys.stderr)
            r = put_image(self, tex)
            self._toast(tr("hl_img_copied") if r == "clip" else r)
        except Exception as e:
            import traceback; traceback.print_exc()
            self._toast(f"{tr('hl_img_fail')} ({e})")

    def _copy_hl_img(self, card: Gtk.Widget):
        try:
            line = next((l for l, c in self._hl_cards if c is card), None)
            r = put_image(self, lines_texture(self, [line]) if line else widget_texture(card))
            self._toast(tr("hl_img_copied") if r == "clip" else r)
        except Exception as e:                      # renderer unavailable, old GTK…
            print(f"copy as image failed: {e}", file=sys.stderr)
            self._toast(tr("hl_img_fail"))

    def _on_open(self, *_):
        if self.current and self.current["commit"].get("url"):
            Gtk.UriLauncher.new(self.current["commit"]["url"]).launch(self, None, None, None)

    def _on_discord(self, *_):
        res = self.current
        if not res:
            return
        if wt.DISCORD_HIGHLIGHTS_ONLY and not res["details"].get("__highlights__"):
            self._toast(tr("discord_no_hl"))          # highlights-only mode: nothing to send
            return
        self.discord_btn.set_sensitive(False)
        def work():
            ok = send_discord(res)
            GLib.idle_add(self._discord_done, res, ok)
        threading.Thread(target=work, daemon=True).start()

    def _discord_done(self, res, ok):
        self.discord_btn.set_sensitive(True)
        if ok:
            with self.lock:
                if res["commit"]["sha"] not in self.state["alerted"]:
                    self.state["alerted"].append(res["commit"]["sha"])
                    wt.save_state(self.state.get("last_sha"), self.state["alerted"])
        self._toast(tr("discord_ok") if ok else tr("discord_fail"))

    def _on_analyse_clicked(self, *_):
        entry = Gtk.Entry(placeholder_text=tr("dlg_placeholder"), activates_default=True)
        dlg = Adw.AlertDialog(heading=tr("dlg_analyse_head"), body=tr("dlg_analyse_body"))
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", tr("cancel"))
        dlg.add_response("go", tr("analyse"))
        dlg.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("go")
        def done(d, resp):
            if resp != "go":
                return
            import re
            m = re.search(r"[0-9a-f]{7,40}", entry.get_text().lower())
            if not m:
                self._toast(tr("bad_ref"))
                return
            ref = m.group(0)
            full = next((s for s in self.rows if s.startswith(ref)), None)
            if full:
                self.listbox.select_row(self.rows[full])
                return
            self._loading(ref)
            def work():
                res = analyze(ref, None, lambda f, k, kw: GLib.idle_add(self._set_progress, ref, f, k, kw))
                GLib.idle_add(self._analysed_manual, res)
            threading.Thread(target=work, daemon=True).start()
        dlg.connect("response", done)
        dlg.present(self)

    def _analysed_manual(self, res):
        if res is None:
            self._toast(tr("not_found"))
            self.stack.set_visible_child_name("empty")
            return
        c = res["commit"]
        self.cache[c["sha"]] = res
        self._save_history()
        self.title.set_title(c["message"] or c["sha"][:7])
        self.title.set_subtitle(f"{c['sha'][:7]} · {c['author']} · {c['date'][:10]}")
        self.listbox.unselect_all()
        self._render(res)
        self.split.set_show_content(True)

    # ---- polling ------------------------------------------------------- #
    def _on_run_toggled(self, btn):
        self.running = btn.get_active()
        btn.set_icon_name("media-playback-pause-symbolic" if self.running else "media-playback-start-symbolic")
        self._toast(tr("watch_on_toast") if self.running else tr("watch_off_toast"))

    def _arm_timer(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
        self._tick_id = GLib.timeout_add_seconds(max(60, wt.POLL_INTERVAL), self._tick)

    def _tick(self):
        if self.running:
            self.poll_now()
        return True

    def poll_now(self):
        self.refresh_versions()
        def work():
            commits = _quiet(wt.fetch_recent_commits, wt.FETCH_DEPTH)
            if commits is None:
                GLib.idle_add(self._toast, net_error_text() or tr("poll_fail"))
                return
            with self.lock:
                last = self.state.get("last_sha")
                alerted = set(self.state.get("alerted", []))
            if last is None:
                with self.lock:
                    self.state["last_sha"] = commits[0]["sha"]
                    wt.save_state(commits[0]["sha"], self.state.get("alerted", []))
                GLib.idle_add(self._fill_list, commits[:LIST_DEPTH])
                return
            new = []
            for c in commits:
                if c["sha"] == last:
                    break
                new.append(c)
            new.reverse()
            GLib.idle_add(self._fill_list, commits[:LIST_DEPTH])
            for c in new:
                res = analyze(c["sha"], c)
                if res is None:
                    return  # keep the anchor, retry next cycle
                GLib.idle_add(self._cache_result, c["sha"], res)
                if res["interesting"] and c["sha"] not in alerted and wt.DISCORD_WEBHOOK_URL \
                        and wt.matches_categories(res["details"], enabled_categories()):
                    if send_discord(res):
                        with self.lock:
                            self.state["alerted"].append(c["sha"])
                with self.lock:
                    self.state["last_sha"] = c["sha"]
                    wt.save_state(c["sha"], self.state["alerted"])
                GLib.idle_add(self._notify, res)
            GLib.idle_add(setattr, self, "last_poll", time.time())
        threading.Thread(target=work, daemon=True).start()

    def _cache_result(self, sha, res):
        self.cache[sha] = res
        self._save_history()
        row = self.rows.get(sha)
        if row:
            row.set_result(res)
            self.listbox.invalidate_filter()
        self._refresh_home()

    def _notify(self, res):
        if not should_notify(res):
            return False
        c = res["commit"]
        msg = c["message"] or c["sha"][:7]
        veh = parse_new_vehicles(res["details"].get("__new__"))
        high = False
        hl = res["details"].get("__highlights__")
        if hl:
            body = "\n".join(hl[:3])
            high = any(l.startswith(("🆕", "📈", "🎉", "🛒", "🚂")) for l in hl)
        elif veh:
            body = tr("hl_new", n=len(veh), names=", ".join(v[0] for v in veh[:5]))
            high = True
        else:
            first = next((v for k, v in res["details"].items() if not k.startswith("__") and v), None)
            body = first[0] if first and isinstance(first[0], str) else ", ".join(res["found"])
        self.get_application().send(c["sha"], tr("notif_title", m=msg), body[:200], c["sha"], high)
        self._toast(tr("new_commit", m=msg))
        return False

    def _update_status(self):
        parts = [tr("watch_on") if self.running else tr("watch_off")]
        if self.last_poll:
            parts.append(tr("last_poll", t=time.strftime("%H:%M", time.localtime(self.last_poll))))
        parts.append(tr("disc_on") if wt.DISCORD_WEBHOOK_URL else tr("disc_off"))
        if net_error_text():
            parts.append("⚠ " + net_error_text())
        self.status.set_label(" · ".join(parts))
        return True

    # ---- preferences ----------------------------------------------------- #
    def show_preferences(self):
        dlg = Adw.PreferencesDialog(title=tr("prefs_title"))
        page = Adw.PreferencesPage()
        dlg.add(page)

        general = Adw.PreferencesGroup(title=tr("prefs_general"))
        combo = Adw.ComboRow(title=tr("prefs_lang"), subtitle=tr("prefs_lang_sub"))
        combo.set_model(Gtk.StringList.new([name for _, name in LANGS]))
        combo.set_selected(next((i for i, (code, _) in enumerate(LANGS) if code == _lang), 0))
        combo.connect("notify::selected", self._on_lang_selected)
        general.add(combo)
        page.add(general)

        watch = Adw.PreferencesGroup(title=tr("prefs_watch"))
        adj = Gtk.Adjustment(value=max(1, round(wt.POLL_INTERVAL / 60)), lower=1, upper=1440,
                             step_increment=1, page_increment=10)
        r1 = Adw.SpinRow(title=tr("prefs_interval"), subtitle=tr("prefs_interval_sub"), adjustment=adj)
        r1.connect("notify::value", self._on_interval_changed)
        watch.add(r1)
        page.add(watch)

        bg = Adw.PreferencesGroup(title=tr("prefs_bg_group"))
        r_bg = Adw.SwitchRow(title=tr("prefs_bg"), subtitle=tr("prefs_bg_sub"), active=_bg_enabled)
        r_bg.connect("notify::active", self._on_bg_toggled)
        bg.add(r_bg)
        r_auto = Adw.SwitchRow(title=tr("prefs_autostart"), subtitle=tr("prefs_autostart_sub"),
                               active=AUTOSTART_FILE.exists())
        r_auto.connect("notify::active", lambda row, _: set_autostart(row.get_active()))
        bg.add(r_auto)
        page.add(bg)

        notif = Adw.PreferencesGroup(title=tr("prefs_notify"))
        nrow = Adw.ComboRow(title=tr("prefs_notify"), subtitle=tr("prefs_notify_sub"))
        nrow.set_model(Gtk.StringList.new([tr("notify_" + m) for m in NOTIFY_MODES]))
        nrow.set_selected(NOTIFY_MODES.index(_notify_mode))
        nrow.connect("notify::selected", self._on_notify_mode)
        notif.add(nrow)
        vrow = Adw.SwitchRow(title=tr("prefs_ver_notif"), subtitle=tr("prefs_ver_notif_sub"),
                             active=load_config().get("notify_versions", True))
        vrow.connect("notify::active", self._on_ver_notif_toggled)
        notif.add(vrow)
        urow = Adw.SwitchRow(title=tr("prefs_update"), subtitle=tr("prefs_update_sub"),
                             active=load_config().get("check_updates", True))
        urow.connect("notify::active", self._on_update_toggled)
        notif.add(urow)
        cats = Adw.ExpanderRow(title=tr("prefs_cats"), subtitle=tr("prefs_cats_sub"))
        on = enabled_categories()
        for cat in NOTIFY_CAT_ORDER:
            sw = Adw.SwitchRow(title=GLib.markup_escape_text(tr("cat_" + cat)), active=on is None or cat in on)   # "&" would break the markup
            sw.connect("notify::active", self._on_category_toggled, cat)
            cats.add_row(sw)
        notif.add(cats)
        trow = Adw.ActionRow(title=tr("notify_test"), activatable=True)
        trow.connect("activated", self._on_notify_test)
        notif.add(trow)
        page.add(notif)

        tok = Adw.PreferencesGroup(title=tr("prefs_token"), description=tr("prefs_token_sub"))
        self._token_row = Adw.PasswordEntryRow(title=tr("prefs_token"), show_apply_button=True)
        self._token_row.set_text(load_config().get("github_token", ""))
        self._token_row.connect("apply", self._on_token_apply)
        tok.add(self._token_row)
        page.add(tok)

        hook = Adw.PreferencesGroup(title=tr("prefs_discord"), description=tr("prefs_discord_sub"))
        self._hook_row = Adw.PasswordEntryRow(title=tr("prefs_webhook"), show_apply_button=True)
        self._hook_row.set_text(load_config().get("discord_webhook", ""))
        self._hook_row.connect("apply", self._on_webhook_apply)
        self._hook_row.connect("changed", lambda r: r.remove_css_class("error"))
        hook.add(self._hook_row)
        self._hl_only_row = Adw.SwitchRow(title=tr("prefs_hl_only"), subtitle=tr("prefs_hl_only_sub"),
                                          active=wt.DISCORD_HIGHLIGHTS_ONLY)
        self._hl_only_row.connect("notify::active", self._on_hl_only_toggled)
        hook.add(self._hl_only_row)
        png_row = Adw.SwitchRow(title=tr("prefs_png"), subtitle=tr("prefs_png_sub"), active=wt.DISCORD_AS_IMAGE)
        png_row.connect("notify::active", self._on_png_toggled)
        hook.add(png_row)
        att_row = Adw.SwitchRow(title=tr("prefs_attach"), subtitle=tr("prefs_attach_sub"), active=wt.DISCORD_ATTACH_IMAGES)
        att_row.connect("notify::active", self._on_attach_toggled)
        hook.add(att_row)
        test_row = Adw.ActionRow(title=tr("prefs_test"), subtitle=tr("prefs_test_sub"))
        test_btn = Gtk.Button(label=tr("prefs_test_btn"), valign=Gtk.Align.CENTER)
        test_btn.connect("clicked", self._on_test_discord)
        test_row.add_suffix(test_btn)
        hook.add(test_row)
        self._hook_status = Gtk.Label(css_classes=["dim-label"], xalign=0, margin_top=6)
        self._set_hook_status()
        hook.add(self._hook_status)
        page.add(hook)
        dlg.present(self)

    def _on_test_discord(self, btn):
        if not wt.DISCORD_WEBHOOK_URL:
            self._toast(tr("test_nohook"))
            return
        btn.set_sensitive(False)

        def work():
            ok = _quiet(wt.send_discord_test)
            GLib.idle_add(btn.set_sensitive, True)
            GLib.idle_add(self._toast, tr("test_ok") if ok else (net_error_text() or tr("test_fail")))
        threading.Thread(target=work, daemon=True).start()

    def _on_bg_toggled(self, row, _):
        global _bg_enabled
        _bg_enabled = row.get_active()
        cfg = load_config()
        cfg["background"] = _bg_enabled
        save_config(cfg)

    def _on_notify_mode(self, combo, _):
        global _notify_mode
        _notify_mode = NOTIFY_MODES[combo.get_selected()]
        cfg = load_config()
        cfg["notify_mode"] = _notify_mode
        save_config(cfg)

    def _on_notify_test(self, *_):
        self.get_application().send("wt-test", tr("app_title"), tr("notify_test_body"))

    def _set_hook_status(self):
        self._hook_status.set_label(tr("prefs_discord_on") if wt.DISCORD_WEBHOOK_URL else tr("prefs_discord_off"))

    def _on_interval_changed(self, row, _):
        minutes = int(row.get_value())
        wt.POLL_INTERVAL = minutes * 60
        cfg = load_config()
        cfg["poll_interval"] = wt.POLL_INTERVAL
        save_config(cfg)
        self._arm_timer()
        self._toast(tr("interval_saved", n=minutes))

    def _on_category_toggled(self, row, _, cat):
        cfg = load_config()
        cur = set(cfg.get("notify_categories") or NOTIFY_CAT_ORDER)
        cur.add(cat) if row.get_active() else cur.discard(cat)
        cfg["notify_categories"] = [c for c in NOTIFY_CAT_ORDER if c in cur]
        save_config(cfg)

    def _on_token_apply(self, row):
        tok = row.get_text().strip()
        cfg = load_config()
        if tok:
            cfg["github_token"] = tok
        else:
            cfg.pop("github_token", None)
        save_config(cfg)
        wt.apply_token(tok)
        self._toast(tr("token_saved") if tok else tr("token_cleared"))

    def _on_update_toggled(self, row, _):
        cfg = load_config()
        cfg["check_updates"] = row.get_active()
        save_config(cfg)

    def _check_update(self):
        """Once per start: tell the person when a newer GitHub release exists (toast with a Download button)."""
        if not load_config().get("check_updates", True):
            return

        def work():
            found = wt.latest_release(APP_VERSION)
            if found:
                GLib.idle_add(self._show_update, *found)
        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, tag, url):
        toast = Adw.Toast(title=tr("update_available", v=tag.lstrip("v")), timeout=0,
                          button_label=tr("update_open"))
        toast.connect("button-clicked", lambda *_: Gio.AppInfo.launch_default_for_uri(url, None))
        self.toasts.add_toast(toast)
        cfg = load_config()
        if cfg.get("last_update_notified") != tag and _notify_mode != "off":
            cfg["last_update_notified"] = tag
            save_config(cfg)
            self.get_application().send("update", tr("update_available", v=tag.lstrip("v")), url)

    def _on_ver_notif_toggled(self, row, _):
        cfg = load_config()
        cfg["notify_versions"] = row.get_active()
        save_config(cfg)

    def _on_attach_toggled(self, row, _):
        wt.DISCORD_ATTACH_IMAGES = row.get_active()
        cfg = load_config()
        cfg["discord_attach_images"] = wt.DISCORD_ATTACH_IMAGES
        save_config(cfg)

    def _on_png_toggled(self, row, _):
        wt.DISCORD_AS_IMAGE = row.get_active()
        cfg = load_config()
        cfg["discord_as_image"] = wt.DISCORD_AS_IMAGE
        save_config(cfg)

    def _on_hl_only_toggled(self, row, _):
        wt.DISCORD_HIGHLIGHTS_ONLY = row.get_active()
        cfg = load_config()
        cfg["discord_highlights_only"] = wt.DISCORD_HIGHLIGHTS_ONLY
        save_config(cfg)

    def _on_webhook_apply(self, row):
        url = row.get_text().strip()
        if url and not WEBHOOK_RE.match(url):
            row.add_css_class("error")
            self._toast(tr("webhook_bad"))
            return
        cfg = load_config()
        if url:
            cfg["discord_webhook"] = url
        else:
            cfg.pop("discord_webhook", None)
        save_config(cfg)
        wt.DISCORD_WEBHOOK_URL = url or ENV_WEBHOOK
        self._set_hook_status()
        self._update_status()
        self.discord_btn.set_sensitive(bool(self.current and self.current["interesting"]) and bool(wt.DISCORD_WEBHOOK_URL))
        self.discord_btn.set_tooltip_text(tr("discord_tip") if wt.DISCORD_WEBHOOK_URL else tr("discord_nohook"))
        self._toast(tr("webhook_saved") if url else tr("webhook_cleared"))

    def _on_lang_selected(self, combo, _):
        global _lang
        code = LANGS[combo.get_selected()][0]
        if code == _lang:
            return
        _lang = code
        wt.UI_LANG = code
        cfg = load_config()
        cfg["lang"] = code
        save_config(cfg)
        self.rebuild_for_language()

    def _toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.win = None
        self._held = False
        self.tray = None

    # An application with no visible window would exit: hold() keeps it alive (and polling) in the background.
    def hold_bg(self):
        if not self._held:
            self.hold()
            self._held = True

    def unhold_bg(self):
        if self._held:
            self.release()
            self._held = False

    def hide_to_background(self):
        if not self.win:
            return
        self.hold_bg()
        self.win.set_visible(False)
        cfg = load_config()
        if not cfg.get("bg_hint_shown"):                      # explain once how to quit for good
            n = Gio.Notification.new(tr("bg_hint_title"))
            n.set_body(tr("bg_hint_body"))
            self.send_notification("bg-hint", n)
            cfg["bg_hint_shown"] = True
            save_config(cfg)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            __import__("gi.repository.Gdk", fromlist=["Gdk"]).Display.get_default(),
            css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for name, cb in (("preferences", lambda *_: self.win and self.win.show_preferences()),
                         ("about", self._on_about),
                         ("background", lambda *_: self.hide_to_background()),
                         ("quit", lambda *_: self.quit())):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("win.search", ["<Control>f"])
        self.set_accels_for_action("win.refresh", ["<Control>r", "F5"])
        self.set_accels_for_action("win.reanalyse", ["<Control><Shift>r"])
        self._start_tray()
        show = Gio.SimpleAction.new("show-commit", GLib.VariantType.new("s"))
        show.connect("activate", lambda _a, p: self._on_show_commit(p.get_string()))
        self.add_action(show)

    # --- notifications ---------------------------------------------------------------------------
    # GNOME only shows (and keeps in its history) Gio.Notification for apps whose <APP_ID>.desktop is
    # installed. Not installed (run from the source folder) -> talk to the notification service directly.
    @staticmethod
    def desktop_installed() -> bool:
        dirs = [os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")]
        dirs += (os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        return any((Path(d) / "applications" / f"{APP_ID}.desktop").exists() for d in dirs if d)

    def send(self, nid: str, title: str, body: str, sha: str = "", high: bool = False):
        if self.desktop_installed():
            n = Gio.Notification.new(title)
            n.set_body(body)
            if high:
                n.set_priority(Gio.NotificationPriority.HIGH)
            if sha:
                n.set_default_action_and_target_value("app.show-commit", GLib.Variant.new_string(sha))
            self.send_notification(nid, n)
            return
        try:
            conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            if not getattr(self, "_fdo_sub", None):          # clicking a notification opens its commit
                self._fdo_sha: dict = {}
                self._fdo_sub = conn.signal_subscribe(
                    "org.freedesktop.Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                    "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, self._fdo_action)
            def done(c, res):
                try:
                    self._fdo_sha[c.call_finish(res).unpack()[0]] = sha
                except Exception as e:
                    print(f"notification failed: {e}", file=sys.stderr)
            conn.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                      "org.freedesktop.Notifications", "Notify",
                      GLib.Variant("(susssasa{sv}i)", (
                          tr("app_title"), 0, APP_ID, title, body, ["default", "Open"],
                          {"urgency": GLib.Variant("y", 2 if high else 1)}, -1)),
                      None, Gio.DBusCallFlags.NONE, 5000, None, done)
        except Exception as e:
            print(f"notification failed: {e}", file=sys.stderr)

    def _fdo_action(self, conn, sender, path, iface, signal, params):
        nid, action = params.unpack()[:2]
        sha = self._fdo_sha.get(nid)
        if action == "default":
            if sha:
                self._on_show_commit(sha)
            else:
                self.show_window()

    # System-tray icon (StatusNotifierItem): left click / "Show window" brings the window back,
    # "Check for new commits" polls now. Silently absent when the desktop has no tray host.
    def _start_tray(self):
        if Tray is None:
            return
        self.tray = Tray(APP_ID, tr("app_title"), [
            (tr("tray_show"), self.show_window),
            (tr("tray_check"), self.check_now),
            None,
            (tr("menu_quit"), self.quit),
        ], self.show_window)
        self.tray.start()

    def show_window(self):
        if self.win is None:
            self.win = Window(self)
        self.win.present()

    def check_now(self):
        if self.win is None:
            self.win = Window(self)
            self.hold_bg()                    # created while hidden: keep the app alive
        self.win.poll_now()

    def do_shutdown(self):
        if self.tray:
            self.tray.stop()
        Adw.Application.do_shutdown(self)

    def _on_show_commit(self, sha):
        if self.win:
            self.win.present()
            self.win.select_commit(sha)

    def _on_about(self, *_):
        win = self.win
        v = getattr(win, "versions", {}) or {}
        about = Adw.AboutDialog(
            application_name=tr("app_title"), application_icon=APP_ID,
            developer_name="Pixtolero", version=APP_VERSION,
            comments=tr("about_comments"), website=APP_URL, issue_url=f"{APP_URL}/issues",
            license_type=Gtk.License.MIT_X11, copyright="© 2026 Pixtolero",
            developers=["Pixtolero https://github.com/pixtolero"],
            release_notes_version=APP_VERSION, release_notes=RELEASE_NOTES.get(_lang, RELEASE_NOTES["en"]))
        about.add_link("War Thunder Datamine", "https://github.com/gszabi99/War-Thunder-Datamine")
        about.add_link("War-Thunder-Live-Version", "https://github.com/gszabi99/War-Thunder-Live-Version")
        about.add_acknowledgement_section(tr("about_thanks"), [
            "gszabi99 — War Thunder Datamine https://github.com/gszabi99/War-Thunder-Datamine",
            "gszabi99 — War-Thunder-Live-Version https://github.com/gszabi99/War-Thunder-Live-Version"])
        about.add_legal_section("Gaijin Entertainment", None, Gtk.License.CUSTOM, tr("about_gaijin"))
        about.set_debug_info("\n".join([
            f"{tr('app_title')} {APP_VERSION}",
            f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
            f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}",
            f"Python {platform.python_version()} on {platform.system()} {platform.release()}",
            f"Watching: {wt.REPO}",
            f"Game versions: dev {v.get('dev') or '?'}, WiP {v.get('wip') or '?'}, regular {v.get('reg') or '?'}",
            f"Sync interval: {wt.POLL_INTERVAL} s",
            f"Notifications: {_notify_mode}",
            f"Background: {'on' if _bg_enabled else 'off'}, autostart: {'on' if AUTOSTART_FILE.exists() else 'off'}",
            f"Discord webhook: {'configured' if wt.DISCORD_WEBHOOK_URL else 'not configured'}",
        ]))
        about.set_debug_info_filename("wt-datamines-auto-analyzer-debug.txt")
        about.present(win)

    def do_activate(self):
        global START_HIDDEN
        if self.win is None:
            self.win = Window(self)
        if START_HIDDEN:                      # --background: keep running, show nothing
            START_HIDDEN = False
            self.hold_bg()
        else:
            self.win.present()


if __name__ == "__main__":
    if "--background" in sys.argv:
        START_HIDDEN = True
        sys.argv.remove("--background")
    sys.exit(App().run(sys.argv))
