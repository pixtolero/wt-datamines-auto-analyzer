#!/usr/bin/env python3
"""GTK4 / libadwaita front-end for wt_datamine_watch.py (put both files in the same folder).

    python3 wt_datamine_gui.py

Requires: python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (libadwaita >= 1.5 for Adw.AlertDialog), requests.
Config is the same as the CLI (DATAMINE_DISCORD_WEBHOOK_URL, GITHUB_TOKEN, DATAMINE_POLL_INTERVAL, ...),
but the sync interval and a custom Discord webhook can also be set in Preferences (saved in ~/.config/wt-datamines/config.json);
the GUI shares the CLI state file, so a commit alerted by one is not alerted again by the other.
"""
import contextlib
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
    "en": "<p>Fewer, more relevant highlights.</p><ul><li>Highlights translated into the interface language (Discord too)</li><li>Search the other analysed commits (history kept between sessions)</li><li>Missions, aircraft features, reworked vehicles, tech tree moves and loadout changes</li><li>Discord: send the highlights as a PNG image instead of embeds</li><li>Update check, GitHub token, notification categories</li><li>Economy summary; weapons and modifications by their in-game names</li><li>Export all the highlights as Markdown, a clipboard image or a PNG file</li></ul>",
    "fr": "<p>Des highlights moins nombreux et plus pertinents.</p><ul><li>Highlights traduits dans la langue de l'interface (Discord aussi)</li><li>Recherche dans les autres commits analysés (historique conservé entre les sessions)</li><li>Missions, caractéristiques d'avions, véhicules retravaillés, arbre technologique et chargements</li><li>Discord : envoi des highlights en image PNG au lieu des embeds</li><li>Vérification des mises à jour, jeton GitHub, catégories de notification</li><li>Synthèse de l'économie ; armes et modifications avec leurs noms en jeu</li><li>Export de tous les highlights en Markdown, image dans le presse-papiers ou fichier PNG</li></ul>",
    "it": "<p>Highlight meno numerosi e più rilevanti.</p><ul><li>Highlight tradotti nella lingua dell'interfaccia (anche su Discord)</li><li>Ricerca negli altri commit analizzati (cronologia conservata tra le sessioni)</li><li>Missioni, caratteristiche degli aerei, veicoli rielaborati, albero tecnologico e configurazioni</li><li>Discord: invio degli highlight come immagine PNG invece degli embed</li><li>Controllo aggiornamenti, token GitHub, categorie di notifica</li><li>Riepilogo dell'economia; armi e modifiche con i nomi del gioco</li><li>Esporta tutti gli highlight in Markdown, immagine negli appunti o file PNG</li></ul>",
    "es": "<p>Highlights menos numerosos y más relevantes.</p><ul><li>Highlights traducidos al idioma de la interfaz (también en Discord)</li><li>Búsqueda en los demás commits analizados (historial conservado entre sesiones)</li><li>Misiones, características de aviones, vehículos reelaborados, árbol tecnológico y configuraciones</li><li>Discord: envío de los highlights como imagen PNG en lugar de embeds</li><li>Comprobación de actualizaciones, token de GitHub, categorías de notificación</li><li>Resumen de economía; armas y modificaciones con sus nombres del juego</li><li>Exporta todos los highlights como Markdown, imagen en el portapapeles o archivo PNG</li></ul>",
    "ru": "<p>Меньше хайлайтов, но важнее.</p><ul><li>Хайлайты переведены на язык интерфейса (в Discord тоже)</li><li>Поиск по другим проанализированным коммитам (история сохраняется между сеансами)</li><li>Миссии, особенности самолётов, переработанная техника, дерево исследований и наборы вооружения</li><li>Discord: отправка хайлайтов картинкой PNG вместо эмбедов</li><li>Проверка обновлений, токен GitHub, категории уведомлений</li><li>Сводка по экономике; вооружение и модификации с игровыми названиями</li><li>Экспорт всех хайлайтов в Markdown, изображением в буфер или файлом PNG</li></ul>",
    "de": "<p>Weniger, aber relevantere Highlights.</p><ul><li>Highlights in der Sprache der Oberfläche (auch auf Discord)</li><li>Suche in den anderen analysierten Commits (Verlauf bleibt zwischen Sitzungen erhalten)</li><li>Missionen, Flugzeugmerkmale, überarbeitete Fahrzeuge, Technologiebaum und Beladungen</li><li>Discord: Highlights als PNG-Bild statt Embeds senden</li><li>Update-Prüfung, GitHub-Token, Benachrichtigungskategorien</li><li>Wirtschaftsübersicht; Waffen und Modifikationen mit Spielnamen</li><li>Alle Highlights als Markdown, Zwischenablage-Bild oder PNG-Datei exportieren</li></ul>",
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

import json  # noqa: E402

wt.migrate_legacy_paths()                 # settings, state and cache of the old layouts move to the XDG folders
CONFIG_FILE = wt.CONFIG_DIR / "config.json"
HISTORY_FILE = wt.CACHE_DIR / "history.json"
NOTIFY_CAT_ORDER = ("vehicles", "br", "images", "economy", "weapons", "sounds", "texts", "other")
LANGS = [("en", "English"), ("fr", "Français"), ("it", "Italiano"), ("es", "Español"), ("ru", "Русский"), ("de", "Deutsch")]

STRINGS = {
    "en": {
        "v_dev": "Dev", "v_wip": "WiP live", "v_reg": "Regular live", "v_tip": "Game versions (dev = datamine, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch", "commits": "Commits",
        "pause_tip": "Pause / resume watching", "refresh_tip": "Check for new commits now (forces the detection without waiting for the next poll)",
        "analyse_tip": "Analyse a commit…", "menu_tip": "Main menu",
        "menu_prefs": "Preferences", "menu_about": "About",
        "hide_empty": "Hide commits without content", "hide_empty_sub": "Version-only and non-notable commits",
        "pick_commit": "Select a commit", "empty_title": "No commit selected",
        "empty_desc": "Pick a commit from the list, or analyse one by its SHA.",
        "loading": "Analysing…", "discord": "Discord", "discord_tip": "Send this analysis to Discord",
        "prefs_update": "Check for updates", "prefs_update_sub": "Tell me when a new release is available on GitHub", "update_available": "New version {v} available", "update_open": "Download", "ver_notif_title": "New game version", "prefs_ver_notif": "Notify version changes", "prefs_ver_notif_sub": "Dev, WiP live and Regular live (Discord: live versions only)",
        "hl_export": "Export", "hl_all_md": "Copy all as Markdown", "hl_all_img": "Copy all as one image", "hl_all_png": "Save all as a PNG file…", "hl_all_md_copied": "Highlights copied",
        "prefs_test": "Send a test message", "prefs_test_sub": "Posts a sample (all categories and an image) to check the webhook and the layout", "prefs_test_btn": "Send", "test_ok": "Test message sent to Discord", "test_fail": "The test message failed", "test_nohook": "Configure the webhook first",
        "net_offline": "No connection to GitHub", "net_timeout": "GitHub is not answering (timeout)", "net_webhook": "Discord webhook error ({code}): check the URL in Preferences",
        "hl_copy_md": "Copy as Markdown", "hl_copy_img": "Copy as image", "hl_md_copied": "Highlight copied", "hl_img_copied": "Image copied", "hl_img_fail": "Could not create the image",
        "p_fetch": "Fetching the commit", "p_files": "Listing files (page {page})", "p_diffs": "Rebuilding diffs {n}/{total}", "p_shop": "Reading the shop", "p_classify": "Classifying changes", "p_build": "Building the analysis", "p_finish": "Finishing",
        "discord_nohook": "Discord webhook not configured (Preferences)",
        "copy_tip": "Copy as Markdown", "open_tip": "Open on GitHub",
        "loading_list": "Loading commits…", "list_fail": "Could not list commits (API limit? export GITHUB_TOKEN).",
        "analysis_fail": "Analysis failed (network or API limit).", "not_found": "Commit not found.",
        "chip_version": "VERSION", "chip_nothing": "NOTHING", "chip_sections_1": "{n} section", "chip_sections_n": "{n} sections",
        "g_version": "Version only", "version_only_title": "This commit only changes the version file",
        "version_only_sub": "no alert is sent", "g_files": "Changed files by category",
        "n_files": "{n} file(s)", "g_new": "New vehicles", "g_br": "BR report", "g_revert": "Revert detected", "more": "+{n} more", "g_images": "Changed images ({n})", "img_loading": "Downloading images…", "img_none": "No image could be downloaded", "more_sections": "{n} more sections not shown (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "Nothing notable in this commit",
        "nothing_sub": "{n} file(s), none match the watched patterns",
        "md_copied": "Markdown copied", "discord_ok": "Sent to Discord", "discord_fail": "Discord send failed",
        "dlg_analyse_head": "Analyse a commit", "dlg_analyse_body": "Paste a SHA (short or full) or a commit URL.",
        "dlg_placeholder": "SHA or GitHub commit URL", "cancel": "Cancel", "analyse": "Analyse",
        "bad_ref": "That is not a commit SHA or URL.",
        "watch_on": "Watching", "watch_off": "Paused", "watch_on_toast": "Watching resumed",
        "watch_off_toast": "Watching paused", "last_poll": "last poll {t}",
        "disc_on": "Discord configured", "disc_off": "Discord not configured",
        "poll_fail": "Could not list commits.", "new_commit": "New commit: {m}",
        "notif_title": "New datamine commit: {m}",
        "prefs_title": "Preferences", "prefs_general": "General", "prefs_lang": "Language",
        "prefs_lang_sub": "Language of the interface (analysis texts stay in English)",
        "prefs_watch": "Watching", "prefs_interval": "Sync interval",
        "prefs_interval_sub": "In minutes (overrides DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Discord webhook", "prefs_discord_on": "Configured", "prefs_discord_off": "Not configured",
        "prefs_discord_sub": "Paste your own webhook URL; empty = use DATAMINE_DISCORD_WEBHOOK_URL",
        "prefs_webhook": "Discord webhook URL", "webhook_bad": "Not a valid Discord webhook URL.",
        "webhook_saved": "Discord webhook saved", "webhook_cleared": "Custom webhook removed", "interval_saved": "Interval: {n} min",
        "about_comments": "GTK4 / libadwaita front-end for the War Thunder datamine watcher",
        "g_highlights": "Highlights",
        "hl_new": "{n} new vehicle(s): {names}",
        "hl_br": "BR changes",
        "new_chip": "NEW {n}",
        "prefs_notify": "Notifications",
        "prefs_notify_sub": "When a new commit has been analysed",
        "notify_off": "Off",
        "notify_vehicles": "New vehicles only",
        "notify_notable": "Notable commits",
        "notify_all": "Every commit",
        "notify_test": "Send a test notification",
        "notify_test_body": "Notifications work.",
        "menu_background": "Run in background",
        "menu_quit": "Quit",
        "prefs_bg_group": "Background",
        "prefs_bg": "Keep running when the window is closed",
        "prefs_bg_sub": "New commits are still checked and notified. Use the menu → Quit to exit.",
        "prefs_autostart": "Start at login (hidden)",
        "prefs_autostart_sub": "Starts in the background without opening the window",
        "bg_hint_title": "Still running in the background",
        "g_hl_images": 'Highlight images ({n})',
        "search_tip": 'Search this commit (Ctrl+F)', "search_placeholder": 'Search sections, vehicles, values…', "search_results": '{n} match(es) in {m} section(s)', "search_none": 'No match', "search_files": '{n} changed file(s) match (paths)', "search_other": '{n} other commit(s) match',
        "prefs_hl_only": 'Highlights only', "prefs_hl_only_sub": 'Send only the highlights (new vehicles, BR changes, pre-orders…) as a short message; commits without highlights are not sent', "discord_no_hl": 'No highlight in this commit: nothing sent to Discord',
        "part": "Part {n}", "sections_range": "Sections {a}–{b} of {n}", "show_more": "Show {n} more",
        "tray_show": "Show window", "tray_check": "Check for new commits",
        "bg_hint_body": "New commits will still trigger notifications. Open the app menu and choose Quit to exit completely.",
        "about_thanks": "Data & thanks",
        "about_gaijin": "Not affiliated with, or endorsed by, Gaijin Entertainment. War Thunder is a trademark of Gaijin Entertainment.",
        "prefs_attach": "Attach the game images", "prefs_attach_sub": "Add the new / changed game images (vehicle art, icons…) to the Discord messages. Turn off to send text only", "prefs_png": "Send highlights as a PNG image", "prefs_png_sub": "Instead of embeds: one picture of all the highlight cards (the images follow). Falls back to embeds if there are none", "prefs_token": "GitHub token",
        "prefs_token_sub": "Raises the API limit from 60 to 5000 requests/hour (no permission needed)",
        "token_saved": "Token saved",
        "token_cleared": "Token removed",
        "prefs_cats": "Notification categories",
        "prefs_cats_sub": "Only notify for the checked kinds of changes",
        "cat_vehicles": "New vehicles",
        "cat_br": "BR changes",
        "cat_images": "Images & camouflages",
        "cat_economy": "Economy",
        "cat_weapons": "Weapons & loadouts",
        "cat_sounds": "Sounds",
        "cat_texts": "Texts & unlocks",
        "cat_other": "Everything else",
        "net_rate_limit": "GitHub rate limit reached, retry in about {minutes} min. Add a GitHub token in Preferences to raise it from 60 to 5000 requests/hour",
        "net_auth": "GitHub refused the token: check it in Preferences → GitHub token"
    },
    "fr": {
        "v_dev": "Dev", "v_wip": "WiP live", "v_reg": "Regular live", "v_tip": "Versions du jeu (dev = datamine, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch", "commits": "Commits",
        "pause_tip": "Pause / reprise de la surveillance", "refresh_tip": "Vérifier les nouveaux commits maintenant (force la détection sans attendre le prochain cycle)",
        "analyse_tip": "Analyser un commit…", "menu_tip": "Menu principal",
        "menu_prefs": "Paramètres", "menu_about": "À propos",
        "hide_empty": "Masquer les commits sans contenu", "hide_empty_sub": "Versions seules et commits sans changement notable",
        "pick_commit": "Sélectionnez un commit", "empty_title": "Aucun commit sélectionné",
        "empty_desc": "Choisissez un commit dans la liste, ou analysez-en un par son SHA.",
        "loading": "Analyse en cours…", "discord": "Discord", "discord_tip": "Envoyer cette analyse sur Discord",
        "prefs_update": "Rechercher les mises à jour", "prefs_update_sub": "Me prévenir quand une nouvelle version est publiée sur GitHub", "update_available": "Nouvelle version {v} disponible", "update_open": "Télécharger", "ver_notif_title": "Nouvelle version du jeu", "prefs_ver_notif": "Notifier les changements de version", "prefs_ver_notif_sub": "Dev, WiP live et Regular live (Discord : versions live uniquement)",
        "hl_export": "Exporter", "hl_all_md": "Tout copier en Markdown", "hl_all_img": "Tout copier en une image", "hl_all_png": "Tout enregistrer en fichier PNG…", "hl_all_md_copied": "Highlights copiés",
        "prefs_test": "Envoyer un message de test", "prefs_test_sub": "Publie un exemple (toutes les catégories et une image) pour vérifier le webhook et la mise en page", "prefs_test_btn": "Envoyer", "test_ok": "Message de test envoyé sur Discord", "test_fail": "Le message de test a échoué", "test_nohook": "Configure d'abord le webhook",
        "net_offline": "Pas de connexion à GitHub", "net_timeout": "GitHub ne répond pas (délai dépassé)", "net_webhook": "Erreur du webhook Discord ({code}) : vérifie l'URL dans les Préférences",
        "hl_copy_md": "Copier en Markdown", "hl_copy_img": "Copier en image", "hl_md_copied": "Highlight copié", "hl_img_copied": "Image copiée", "hl_img_fail": "Impossible de créer l'image",
        "p_fetch": "Récupération du commit", "p_files": "Liste des fichiers (page {page})", "p_diffs": "Reconstruction des diffs {n}/{total}", "p_shop": "Lecture de la boutique", "p_classify": "Classement des changements", "p_build": "Construction de l'analyse", "p_finish": "Finalisation",
        "discord_nohook": "Webhook Discord non configuré (Paramètres)",
        "copy_tip": "Copier en Markdown", "open_tip": "Ouvrir sur GitHub",
        "loading_list": "Chargement des commits…", "list_fail": "Impossible de lister les commits (limite d'API ? exportez GITHUB_TOKEN).",
        "analysis_fail": "Échec de l'analyse (réseau ou limite d'API).", "not_found": "Commit introuvable.",
        "chip_version": "VERSION", "chip_nothing": "RIEN", "chip_sections_1": "{n} section", "chip_sections_n": "{n} sections",
        "g_version": "Version seule", "version_only_title": "Ce commit ne change que le fichier version",
        "version_only_sub": "aucune alerte n'est envoyée", "g_files": "Fichiers modifiés par catégorie",
        "n_files": "{n} fichier(s)", "g_new": "Nouveaux véhicules", "g_br": "Rapport BR", "g_revert": "Revert détecté", "more": "+{n} de plus", "g_images": "Images modifiées ({n})", "img_loading": "Téléchargement des images…", "img_none": "Aucune image téléchargeable", "more_sections": "{n} sections de plus non affichées (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "Rien de notable dans ce commit",
        "nothing_sub": "{n} fichier(s), aucun ne correspond aux motifs surveillés",
        "md_copied": "Markdown copié", "discord_ok": "Envoyé sur Discord", "discord_fail": "Échec de l'envoi Discord",
        "dlg_analyse_head": "Analyser un commit", "dlg_analyse_body": "Collez un SHA (court ou complet) ou l'URL d'un commit.",
        "dlg_placeholder": "SHA ou URL de commit GitHub", "cancel": "Annuler", "analyse": "Analyser",
        "bad_ref": "Ce n'est pas un SHA ni une URL de commit.",
        "watch_on": "Surveillance active", "watch_off": "En pause", "watch_on_toast": "Surveillance active",
        "watch_off_toast": "Surveillance en pause", "last_poll": "dernier poll {t}",
        "disc_on": "Discord configuré", "disc_off": "Discord non configuré",
        "poll_fail": "Impossible de lister les commits.", "new_commit": "Nouveau commit : {m}",
        "notif_title": "Nouveau commit datamine : {m}",
        "prefs_title": "Paramètres", "prefs_general": "Général", "prefs_lang": "Langue",
        "prefs_lang_sub": "Langue de l'interface (les textes d'analyse restent en anglais)",
        "prefs_watch": "Surveillance", "prefs_interval": "Intervalle de synchronisation",
        "prefs_interval_sub": "En minutes (remplace DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Webhook Discord", "prefs_discord_on": "Configuré", "prefs_discord_off": "Non configuré",
        "prefs_discord_sub": "Collez votre propre URL de webhook ; vide = utiliser DATAMINE_DISCORD_WEBHOOK_URL",
        "prefs_webhook": "URL du webhook Discord", "webhook_bad": "URL de webhook Discord invalide.",
        "webhook_saved": "Webhook Discord enregistré", "webhook_cleared": "Webhook personnalisé retiré", "interval_saved": "Intervalle : {n} min",
        "about_comments": "Interface GTK4 / libadwaita pour la surveillance du datamine War Thunder",
        "g_highlights": "À retenir",
        "hl_new": "{n} nouveau(x) véhicule(s) : {names}",
        "hl_br": "Changements de BR",
        "new_chip": "NOUVEAU {n}",
        "prefs_notify": "Notifications",
        "prefs_notify_sub": "Quand un nouveau commit a été analysé",
        "notify_off": "Désactivées",
        "notify_vehicles": "Nouveaux véhicules seulement",
        "notify_notable": "Commits notables",
        "notify_all": "Tous les commits",
        "notify_test": "Envoyer une notification de test",
        "notify_test_body": "Les notifications fonctionnent.",
        "menu_background": "Passer en arrière-plan",
        "menu_quit": "Quitter",
        "prefs_bg_group": "Arrière-plan",
        "prefs_bg": "Continuer en fond à la fermeture de la fenêtre",
        "prefs_bg_sub": "Les nouveaux commits sont toujours vérifiés et notifiés. Menu → Quitter pour fermer.",
        "prefs_autostart": "Démarrer à l'ouverture de session (masquée)",
        "prefs_autostart_sub": "Démarre en arrière-plan sans ouvrir la fenêtre",
        "bg_hint_title": "Toujours actif en arrière-plan",
        "g_hl_images": 'Images des highlights ({n})',
        "search_tip": 'Rechercher dans ce commit (Ctrl+F)', "search_placeholder": 'Rechercher une section, un véhicule, une valeur…', "search_results": '{n} résultat(s) dans {m} section(s)', "search_none": 'Aucun résultat', "search_files": '{n} fichier(s) modifié(s) correspondent (chemins)', "search_other": '{n} autre(s) commit(s) correspondent',
        "prefs_hl_only": 'Highlights uniquement', "prefs_hl_only_sub": "N'envoyer que les highlights (nouveaux véhicules, changements de BR, pre-orders…) en message court ; les commits sans highlight ne sont pas envoyés", "discord_no_hl": 'Aucun highlight dans ce commit : rien envoyé sur Discord',
        "part": "Partie {n}", "sections_range": "Sections {a}–{b} sur {n}", "show_more": "Afficher {n} de plus",
        "tray_show": "Afficher la fenêtre", "tray_check": "Vérifier les nouveaux commits",
        "bg_hint_body": "Les nouveaux commits déclencheront toujours une notification. Menu de l'app → Quitter pour fermer complètement.",
        "about_thanks": "Données & remerciements",
        "about_gaijin": "Non affilié à Gaijin Entertainment ni approuvé par celle-ci. War Thunder est une marque de Gaijin Entertainment.",
        "prefs_attach": "Joindre les images du jeu", "prefs_attach_sub": "Ajoute les images nouvelles / modifiées du jeu (visuels de véhicules, icônes…) aux messages Discord. Désactivez pour n'envoyer que du texte", "prefs_png": "Envoyer les highlights en image PNG", "prefs_png_sub": "Au lieu des embeds : une image de toutes les cartes de highlights (les images suivent). Retour aux embeds s'il n'y en a pas", "prefs_token": "Jeton GitHub",
        "prefs_token_sub": "Passe la limite de l'API de 60 à 5000 requêtes/heure (aucune permission requise)",
        "token_saved": "Jeton enregistré",
        "token_cleared": "Jeton supprimé",
        "prefs_cats": "Catégories de notification",
        "prefs_cats_sub": "Ne notifier que les types de changements cochés",
        "cat_vehicles": "Nouveaux véhicules",
        "cat_br": "Changements de BR",
        "cat_images": "Images et camouflages",
        "cat_economy": "Économie",
        "cat_weapons": "Armes et chargements",
        "cat_sounds": "Sons",
        "cat_texts": "Textes et déblocages",
        "cat_other": "Tout le reste",
        "net_rate_limit": "Limite de requêtes GitHub atteinte, réessai dans environ {minutes} min. Ajoute un jeton GitHub dans les Préférences pour passer de 60 à 5000 requêtes/heure",
        "net_auth": "GitHub a refusé le jeton : vérifie-le dans Préférences → Jeton GitHub"
    },
    "it": {
        "v_dev": "Dev",
        "v_wip": "WiP live",
        "v_reg": "Regular live",
        "v_tip": "Versioni del gioco (dev = datamine, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch",
        "commits": "Commit",
        "pause_tip": "Metti in pausa / riprendi il monitoraggio",
        "refresh_tip": "Controlla subito i nuovi commit (forza il rilevamento senza attendere il prossimo ciclo)",
        "analyse_tip": "Analizza un commit…",
        "menu_tip": "Menu principale",
        "menu_prefs": "Impostazioni",
        "menu_about": "Informazioni",
        "hide_empty": "Nascondi i commit senza contenuto",
        "hide_empty_sub": "Solo versione e commit non rilevanti",
        "pick_commit": "Seleziona un commit",
        "empty_title": "Nessun commit selezionato",
        "empty_desc": "Scegli un commit dall'elenco oppure analizzane uno tramite il suo SHA.",
        "loading": "Analisi in corso…",
        "hl_all_png": "Salva tutto come file PNG…", "prefs_update": "Controlla gli aggiornamenti", "prefs_update_sub": "Avvisami quando è disponibile una nuova versione su GitHub", "update_available": "Nuova versione {v} disponibile", "update_open": "Scarica", "ver_notif_title": "Nuova versione del gioco", "prefs_ver_notif": "Notifica i cambi di versione", "prefs_ver_notif_sub": "Dev, WiP live e Regular live (Discord: solo versioni live)",
        "hl_export": "Esporta", "hl_all_md": "Copia tutto come Markdown", "hl_all_img": "Copia tutto come un'immagine", "hl_all_md_copied": "Highlight copiati",
        "prefs_test": "Invia un messaggio di prova", "prefs_test_sub": "Pubblica un esempio (tutte le categorie e un'immagine) per verificare il webhook e il layout", "prefs_test_btn": "Invia", "test_ok": "Messaggio di prova inviato su Discord", "test_fail": "Il messaggio di prova non è riuscito", "test_nohook": "Configura prima il webhook",
        "net_offline": "Nessuna connessione a GitHub", "net_timeout": "GitHub non risponde (timeout)", "net_webhook": "Errore del webhook Discord ({code}): controlla l'URL nelle Preferenze",
        "hl_copy_md": "Copia come Markdown", "hl_copy_img": "Copia come immagine", "hl_md_copied": "Highlight copiato", "hl_img_copied": "Immagine copiata", "hl_img_fail": "Impossibile creare l'immagine",
        "p_fetch": "Recupero del commit", "p_files": "Elenco dei file (pagina {page})", "p_diffs": "Ricostruzione dei diff {n}/{total}", "p_shop": "Lettura del negozio", "p_classify": "Classificazione delle modifiche", "p_build": "Creazione dell'analisi", "p_finish": "Completamento",
        "discord": "Discord",
        "discord_tip": "Invia questa analisi su Discord",
        "discord_nohook": "Webhook Discord non configurato (Impostazioni)",
        "copy_tip": "Copia come Markdown",
        "open_tip": "Apri su GitHub",
        "loading_list": "Caricamento dei commit…",
        "list_fail": "Impossibile elencare i commit (limite API? esporta GITHUB_TOKEN).",
        "analysis_fail": "Analisi non riuscita (rete o limite API).",
        "not_found": "Commit non trovato.",
        "chip_version": "VERSIONE",
        "chip_nothing": "NIENTE",
        "chip_sections_1": "{n} sezione",
        "chip_sections_n": "{n} sezioni",
        "g_version": "Solo versione",
        "version_only_title": "Questo commit modifica solo il file version",
        "version_only_sub": "nessun avviso inviato",
        "g_files": "File modificati per categoria",
        "n_files": "{n} file",
        "g_new": "Nuovi veicoli",
        "g_br": "Report BR",
        "g_revert": "Revert rilevato",
        "more": "+{n} altri",
        "g_images": "Immagini modificate ({n})",
        "img_loading": "Download delle immagini…",
        "img_none": "Nessuna immagine scaricabile",
        "more_sections": "{n} sezioni in più non mostrate (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "Niente di rilevante in questo commit",
        "nothing_sub": "{n} file, nessuno corrisponde ai pattern monitorati",
        "md_copied": "Markdown copiato",
        "discord_ok": "Inviato su Discord",
        "discord_fail": "Invio su Discord non riuscito",
        "dlg_analyse_head": "Analizza un commit",
        "dlg_analyse_body": "Incolla un SHA (corto o completo) o l'URL di un commit.",
        "dlg_placeholder": "SHA o URL del commit GitHub",
        "cancel": "Annulla",
        "analyse": "Analizza",
        "bad_ref": "Non è un SHA né un URL di commit.",
        "watch_on": "Monitoraggio attivo",
        "watch_off": "In pausa",
        "watch_on_toast": "Monitoraggio ripreso",
        "watch_off_toast": "Monitoraggio in pausa",
        "last_poll": "ultimo controllo {t}",
        "disc_on": "Discord configurato",
        "disc_off": "Discord non configurato",
        "poll_fail": "Impossibile elencare i commit.",
        "new_commit": "Nuovo commit: {m}",
        "notif_title": "Nuovo commit del datamine: {m}",
        "prefs_title": "Impostazioni",
        "prefs_general": "Generali",
        "prefs_lang": "Lingua",
        "prefs_lang_sub": "Lingua dell'interfaccia (i testi dell'analisi restano in inglese)",
        "prefs_watch": "Monitoraggio",
        "prefs_interval": "Intervallo di sincronizzazione",
        "prefs_interval_sub": "In minuti (sostituisce DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Webhook Discord",
        "prefs_discord_on": "Configurato",
        "prefs_discord_off": "Non configurato",
        "prefs_discord_sub": "Incolla l'URL del tuo webhook; vuoto = usa DATAMINE_DISCORD_WEBHOOK_URL",
        "prefs_webhook": "URL del webhook Discord",
        "webhook_bad": "URL del webhook Discord non valido.",
        "webhook_saved": "Webhook Discord salvato",
        "webhook_cleared": "Webhook personalizzato rimosso",
        "interval_saved": "Intervallo: {n} min",
        "about_comments": "Interfaccia GTK4 / libadwaita per il monitoraggio del datamine di War Thunder",
        "g_highlights": "In evidenza",
        "hl_new": "{n} nuovo/i veicolo/i: {names}",
        "hl_br": "Modifiche ai BR",
        "new_chip": "NUOVO {n}",
        "prefs_notify": "Notifiche",
        "prefs_notify_sub": "Quando un nuovo commit è stato analizzato",
        "notify_off": "Disattivate",
        "notify_vehicles": "Solo nuovi veicoli",
        "notify_notable": "Commit rilevanti",
        "notify_all": "Ogni commit",
        "notify_test": "Invia una notifica di prova",
        "notify_test_body": "Le notifiche funzionano.",
        "menu_background": "Esegui in background",
        "menu_quit": "Esci",
        "prefs_bg_group": "Esecuzione in background",
        "prefs_bg": "Continua in background alla chiusura della finestra",
        "prefs_bg_sub": "I nuovi commit vengono ancora controllati e notificati. Menu → Esci per chiudere.",
        "prefs_autostart": "Avvia all'accesso (nascosta)",
        "prefs_autostart_sub": "Si avvia in background senza aprire la finestra",
        "bg_hint_title": "Ancora attivo in background",
        "g_hl_images": 'Immagini degli highlight ({n})',
        "search_tip": 'Cerca in questo commit (Ctrl+F)', "search_placeholder": 'Cerca sezioni, veicoli, valori…', "search_results": '{n} risultati in {m} sezioni', "search_none": 'Nessun risultato', "search_files": '{n} file modificati corrispondono (percorsi)', "search_other": '{n} altri commit corrispondono',
        "prefs_hl_only": 'Solo highlight', "prefs_hl_only_sub": 'Invia solo gli highlight (nuovi veicoli, modifiche ai BR, preordini…) in un messaggio breve; i commit senza highlight non vengono inviati', "discord_no_hl": 'Nessun highlight in questo commit: nulla inviato a Discord',
        "part": "Parte {n}", "sections_range": "Sezioni {a}–{b} di {n}", "show_more": "Mostra altri {n}",
        "tray_show": "Mostra la finestra", "tray_check": "Controlla nuovi commit",
        "bg_hint_body": "I nuovi commit invieranno comunque notifiche. Menu dell'app → Esci per chiudere del tutto.",
        "about_thanks": "Dati e ringraziamenti",
        "about_gaijin": "Non affiliato né approvato da Gaijin Entertainment. War Thunder è un marchio di Gaijin Entertainment.",
        "prefs_attach": "Allega le immagini del gioco", "prefs_attach_sub": "Aggiunge le immagini nuove / modificate del gioco (grafiche dei veicoli, icone…) ai messaggi Discord. Disattiva per inviare solo testo", "prefs_png": "Invia gli highlight come immagine PNG", "prefs_png_sub": "Al posto degli embed: un'immagine con tutte le schede degli highlight (seguono le immagini). Se non ce ne sono, usa gli embed", "prefs_token": "Token GitHub",
        "prefs_token_sub": "Porta il limite dell'API da 60 a 5000 richieste/ora (nessun permesso richiesto)",
        "token_saved": "Token salvato",
        "token_cleared": "Token rimosso",
        "prefs_cats": "Categorie di notifica",
        "prefs_cats_sub": "Notifica solo i tipi di modifiche selezionati",
        "cat_vehicles": "Nuovi veicoli",
        "cat_br": "Cambi di BR",
        "cat_images": "Immagini e mimetiche",
        "cat_economy": "Economia",
        "cat_weapons": "Armi e configurazioni",
        "cat_sounds": "Suoni",
        "cat_texts": "Testi e sblocchi",
        "cat_other": "Tutto il resto",
        "net_rate_limit": "Limite di richieste GitHub raggiunto, riprova tra circa {minutes} min. Aggiungi un token GitHub nelle Preferenze per passare da 60 a 5000 richieste/ora",
        "net_auth": "GitHub ha rifiutato il token: controllalo in Preferenze → Token GitHub"
    },
    "es": {
        "v_dev": "Dev",
        "v_wip": "WiP live",
        "v_reg": "Regular live",
        "v_tip": "Versiones del juego (dev = datamine, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch",
        "commits": "Commits",
        "pause_tip": "Pausar / reanudar la vigilancia",
        "refresh_tip": "Buscar nuevos commits ahora (fuerza la detección sin esperar al siguiente ciclo)",
        "analyse_tip": "Analizar un commit…",
        "menu_tip": "Menú principal",
        "menu_prefs": "Preferencias",
        "menu_about": "Acerca de",
        "hide_empty": "Ocultar commits sin contenido",
        "hide_empty_sub": "Solo versión y commits sin cambios relevantes",
        "pick_commit": "Selecciona un commit",
        "empty_title": "Ningún commit seleccionado",
        "empty_desc": "Elige un commit de la lista o analiza uno por su SHA.",
        "loading": "Analizando…",
        "hl_all_png": "Guardar todo como archivo PNG…", "prefs_update": "Buscar actualizaciones", "prefs_update_sub": "Avisarme cuando haya una nueva versión en GitHub", "update_available": "Nueva versión {v} disponible", "update_open": "Descargar", "ver_notif_title": "Nueva versión del juego", "prefs_ver_notif": "Notificar cambios de versión", "prefs_ver_notif_sub": "Dev, WiP live y Regular live (Discord: solo versiones live)",
        "hl_export": "Exportar", "hl_all_md": "Copiar todo como Markdown", "hl_all_img": "Copiar todo como una imagen", "hl_all_md_copied": "Highlights copiados",
        "prefs_test": "Enviar un mensaje de prueba", "prefs_test_sub": "Publica un ejemplo (todas las categorías y una imagen) para comprobar el webhook y el diseño", "prefs_test_btn": "Enviar", "test_ok": "Mensaje de prueba enviado a Discord", "test_fail": "El mensaje de prueba falló", "test_nohook": "Configura primero el webhook",
        "net_offline": "Sin conexión con GitHub", "net_timeout": "GitHub no responde (tiempo agotado)", "net_webhook": "Error del webhook de Discord ({code}): revisa la URL en Preferencias",
        "hl_copy_md": "Copiar como Markdown", "hl_copy_img": "Copiar como imagen", "hl_md_copied": "Highlight copiado", "hl_img_copied": "Imagen copiada", "hl_img_fail": "No se pudo crear la imagen",
        "p_fetch": "Obteniendo el commit", "p_files": "Lista de archivos (página {page})", "p_diffs": "Reconstruyendo diffs {n}/{total}", "p_shop": "Leyendo la tienda", "p_classify": "Clasificando cambios", "p_build": "Creando el análisis", "p_finish": "Terminando",
        "discord": "Discord",
        "discord_tip": "Enviar este análisis a Discord",
        "discord_nohook": "Webhook de Discord no configurado (Preferencias)",
        "copy_tip": "Copiar como Markdown",
        "open_tip": "Abrir en GitHub",
        "loading_list": "Cargando commits…",
        "list_fail": "No se pudo listar los commits (¿límite de la API? exporta GITHUB_TOKEN).",
        "analysis_fail": "Falló el análisis (red o límite de la API).",
        "not_found": "Commit no encontrado.",
        "chip_version": "VERSIÓN",
        "chip_nothing": "NADA",
        "chip_sections_1": "{n} sección",
        "chip_sections_n": "{n} secciones",
        "g_version": "Solo versión",
        "version_only_title": "Este commit solo modifica el archivo de versión",
        "version_only_sub": "no se envía ninguna alerta",
        "g_files": "Archivos modificados por categoría",
        "n_files": "{n} archivo(s)",
        "g_new": "Vehículos nuevos",
        "g_br": "Informe de BR",
        "g_revert": "Revert detectado",
        "more": "+{n} más",
        "g_images": "Imágenes modificadas ({n})",
        "img_loading": "Descargando imágenes…",
        "img_none": "No se pudo descargar ninguna imagen",
        "more_sections": "{n} secciones más no mostradas (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "Nada relevante en este commit",
        "nothing_sub": "{n} archivo(s), ninguno coincide con los patrones vigilados",
        "md_copied": "Markdown copiado",
        "discord_ok": "Enviado a Discord",
        "discord_fail": "Error al enviar a Discord",
        "dlg_analyse_head": "Analizar un commit",
        "dlg_analyse_body": "Pega un SHA (corto o completo) o la URL de un commit.",
        "dlg_placeholder": "SHA o URL del commit de GitHub",
        "cancel": "Cancelar",
        "analyse": "Analizar",
        "bad_ref": "Eso no es un SHA ni una URL de commit.",
        "watch_on": "Vigilando",
        "watch_off": "En pausa",
        "watch_on_toast": "Vigilancia reanudada",
        "watch_off_toast": "Vigilancia en pausa",
        "last_poll": "última consulta {t}",
        "disc_on": "Discord configurado",
        "disc_off": "Discord sin configurar",
        "poll_fail": "No se pudo listar los commits.",
        "new_commit": "Nuevo commit: {m}",
        "notif_title": "Nuevo commit del datamine: {m}",
        "prefs_title": "Preferencias",
        "prefs_general": "General",
        "prefs_lang": "Idioma",
        "prefs_lang_sub": "Idioma de la interfaz (los textos del análisis siguen en inglés)",
        "prefs_watch": "Vigilancia",
        "prefs_interval": "Intervalo de sincronización",
        "prefs_interval_sub": "En minutos (sustituye a DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Webhook de Discord",
        "prefs_discord_on": "Configurado",
        "prefs_discord_off": "Sin configurar",
        "prefs_discord_sub": "Pega la URL de tu webhook; vacío = usar DATAMINE_DISCORD_WEBHOOK_URL",
        "prefs_webhook": "URL del webhook de Discord",
        "webhook_bad": "URL de webhook de Discord no válida.",
        "webhook_saved": "Webhook de Discord guardado",
        "webhook_cleared": "Webhook personalizado eliminado",
        "interval_saved": "Intervalo: {n} min",
        "about_comments": "Interfaz GTK4 / libadwaita para el vigilante del datamine de War Thunder",
        "g_highlights": "Destacado",
        "hl_new": "{n} vehículo(s) nuevo(s): {names}",
        "hl_br": "Cambios de BR",
        "new_chip": "NUEVO {n}",
        "prefs_notify": "Notificaciones",
        "prefs_notify_sub": "Cuando se ha analizado un commit nuevo",
        "notify_off": "Desactivadas",
        "notify_vehicles": "Solo vehículos nuevos",
        "notify_notable": "Commits relevantes",
        "notify_all": "Todos los commits",
        "notify_test": "Enviar una notificación de prueba",
        "notify_test_body": "Las notificaciones funcionan.",
        "menu_background": "Pasar a segundo plano",
        "menu_quit": "Salir",
        "prefs_bg_group": "Segundo plano",
        "prefs_bg": "Seguir en segundo plano al cerrar la ventana",
        "prefs_bg_sub": "Los commits nuevos se siguen comprobando y notificando. Menú → Salir para cerrar.",
        "prefs_autostart": "Iniciar al iniciar sesión (oculta)",
        "prefs_autostart_sub": "Se inicia en segundo plano sin abrir la ventana",
        "bg_hint_title": "Sigue activo en segundo plano",
        "g_hl_images": 'Imágenes de los destacados ({n})',
        "search_tip": 'Buscar en este commit (Ctrl+F)', "search_placeholder": 'Buscar secciones, vehículos, valores…', "search_results": '{n} resultados en {m} secciones', "search_none": 'Sin resultados', "search_files": '{n} archivos modificados coinciden (rutas)', "search_other": '{n} commits más coinciden',
        "prefs_hl_only": 'Solo destacados', "prefs_hl_only_sub": 'Envía solo los destacados (vehículos nuevos, cambios de BR, reservas…) en un mensaje corto; los commits sin destacados no se envían', "discord_no_hl": 'Ningún destacado en este commit: nada enviado a Discord',
        "part": "Parte {n}", "sections_range": "Secciones {a}–{b} de {n}", "show_more": "Mostrar {n} más",
        "tray_show": "Mostrar ventana", "tray_check": "Buscar nuevos commits",
        "bg_hint_body": "Los commits nuevos seguirán enviando notificaciones. Menú de la app → Salir para cerrar del todo.",
        "about_thanks": "Datos y agradecimientos",
        "about_gaijin": "No está afiliado ni respaldado por Gaijin Entertainment. War Thunder es una marca de Gaijin Entertainment.",
        "prefs_attach": "Adjuntar las imágenes del juego", "prefs_attach_sub": "Añade las imágenes nuevas / modificadas del juego (arte de vehículos, iconos…) a los mensajes de Discord. Desactívalo para enviar solo texto", "prefs_png": "Enviar los highlights como imagen PNG", "prefs_png_sub": "En lugar de embeds: una imagen con todas las tarjetas de highlights (las imágenes van después). Si no hay, se usan embeds", "prefs_token": "Token de GitHub",
        "prefs_token_sub": "Sube el límite de la API de 60 a 5000 solicitudes/hora (sin permisos)",
        "token_saved": "Token guardado",
        "token_cleared": "Token eliminado",
        "prefs_cats": "Categorías de notificación",
        "prefs_cats_sub": "Notificar solo los tipos de cambios marcados",
        "cat_vehicles": "Vehículos nuevos",
        "cat_br": "Cambios de BR",
        "cat_images": "Imágenes y camuflajes",
        "cat_economy": "Economía",
        "cat_weapons": "Armas y configuraciones",
        "cat_sounds": "Sonidos",
        "cat_texts": "Textos y desbloqueos",
        "cat_other": "Todo lo demás",
        "net_rate_limit": "Límite de solicitudes de GitHub alcanzado, reintenta en unos {minutes} min. Añade un token de GitHub en Preferencias para pasar de 60 a 5000 solicitudes/hora",
        "net_auth": "GitHub rechazó el token: revísalo en Preferencias → Token de GitHub"
    },
    "ru": {
        "v_dev": "Dev",
        "v_wip": "WiP live",
        "v_reg": "Regular live",
        "v_tip": "Версии игры (dev = датамайн, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch",
        "commits": "Коммиты",
        "pause_tip": "Приостановить / возобновить слежение",
        "refresh_tip": "Проверить новые коммиты сейчас (принудительно, не дожидаясь следующего цикла)",
        "analyse_tip": "Проанализировать коммит…",
        "menu_tip": "Главное меню",
        "menu_prefs": "Настройки",
        "menu_about": "О программе",
        "hide_empty": "Скрывать коммиты без содержимого",
        "hide_empty_sub": "Только версия и незначимые коммиты",
        "pick_commit": "Выберите коммит",
        "empty_title": "Коммит не выбран",
        "empty_desc": "Выберите коммит из списка или проанализируйте любой по его SHA.",
        "loading": "Анализ…",
        "hl_all_png": "Сохранить всё как PNG-файл…", "prefs_update": "Проверять обновления", "prefs_update_sub": "Сообщать о новой версии на GitHub", "update_available": "Доступна новая версия {v}", "update_open": "Скачать", "ver_notif_title": "Новая версия игры", "prefs_ver_notif": "Уведомлять о смене версий", "prefs_ver_notif_sub": "Dev, WiP live и Regular live (Discord: только live-версии)",
        "hl_export": "Экспорт", "hl_all_md": "Копировать всё как Markdown", "hl_all_img": "Копировать всё одним изображением", "hl_all_md_copied": "Скопировано",
        "prefs_test": "Отправить тестовое сообщение", "prefs_test_sub": "Публикует пример (все категории и изображение), чтобы проверить вебхук и оформление", "prefs_test_btn": "Отправить", "test_ok": "Тестовое сообщение отправлено в Discord", "test_fail": "Не удалось отправить тестовое сообщение", "test_nohook": "Сначала настройте вебхук",
        "net_offline": "Нет соединения с GitHub", "net_timeout": "GitHub не отвечает (тайм-аут)", "net_webhook": "Ошибка вебхука Discord ({code}): проверьте URL в настройках",
        "hl_copy_md": "Копировать как Markdown", "hl_copy_img": "Копировать как изображение", "hl_md_copied": "Скопировано", "hl_img_copied": "Изображение скопировано", "hl_img_fail": "Не удалось создать изображение",
        "p_fetch": "Получение коммита", "p_files": "Список файлов (стр. {page})", "p_diffs": "Восстановление диффов {n}/{total}", "p_shop": "Чтение магазина", "p_classify": "Классификация изменений", "p_build": "Построение анализа", "p_finish": "Завершение",
        "discord": "Discord",
        "discord_tip": "Отправить этот анализ в Discord",
        "discord_nohook": "Вебхук Discord не настроен (Настройки)",
        "copy_tip": "Копировать как Markdown",
        "open_tip": "Открыть на GitHub",
        "loading_list": "Загрузка коммитов…",
        "list_fail": "Не удалось получить список коммитов (лимит API? задайте GITHUB_TOKEN).",
        "analysis_fail": "Не удалось выполнить анализ (сеть или лимит API).",
        "not_found": "Коммит не найден.",
        "chip_version": "ВЕРСИЯ",
        "chip_nothing": "ПУСТО",
        "chip_sections_1": "{n} раздел",
        "chip_sections_n": "{n} разд.",
        "g_version": "Только версия",
        "version_only_title": "Этот коммит меняет только файл version",
        "version_only_sub": "оповещение не отправляется",
        "g_files": "Изменённые файлы по категориям",
        "n_files": "файлов: {n}",
        "g_new": "Новая техника",
        "g_br": "Отчёт по БР",
        "g_revert": "Обнаружен откат",
        "more": "ещё {n}",
        "g_images": "Изменённые изображения ({n})",
        "img_loading": "Загрузка изображений…",
        "img_none": "Не удалось загрузить ни одного изображения",
        "more_sections": "Ещё разделов не показано: {n} (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "В этом коммите нет ничего значимого",
        "nothing_sub": "файлов: {n}, ни один не соответствует отслеживаемым шаблонам",
        "md_copied": "Markdown скопирован",
        "discord_ok": "Отправлено в Discord",
        "discord_fail": "Не удалось отправить в Discord",
        "dlg_analyse_head": "Анализ коммита",
        "dlg_analyse_body": "Вставьте SHA (короткий или полный) или URL коммита.",
        "dlg_placeholder": "SHA или URL коммита GitHub",
        "cancel": "Отмена",
        "analyse": "Анализировать",
        "bad_ref": "Это не SHA и не URL коммита.",
        "watch_on": "Слежение включено",
        "watch_off": "Пауза",
        "watch_on_toast": "Слежение возобновлено",
        "watch_off_toast": "Слежение приостановлено",
        "last_poll": "последняя проверка {t}",
        "disc_on": "Discord настроен",
        "disc_off": "Discord не настроен",
        "poll_fail": "Не удалось получить список коммитов.",
        "new_commit": "Новый коммит: {m}",
        "notif_title": "Новый коммит датамайна: {m}",
        "prefs_title": "Настройки",
        "prefs_general": "Общие",
        "prefs_lang": "Язык",
        "prefs_lang_sub": "Язык интерфейса (тексты анализа остаются на английском)",
        "prefs_watch": "Слежение",
        "prefs_interval": "Интервал синхронизации",
        "prefs_interval_sub": "В минутах (заменяет DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Вебхук Discord",
        "prefs_discord_on": "Настроен",
        "prefs_discord_off": "Не настроен",
        "prefs_discord_sub": "Вставьте URL своего вебхука; пусто = DATAMINE_DISCORD_WEBHOOK_URL",
        "prefs_webhook": "URL вебхука Discord",
        "webhook_bad": "Недопустимый URL вебхука Discord.",
        "webhook_saved": "Вебхук Discord сохранён",
        "webhook_cleared": "Собственный вебхук удалён",
        "interval_saved": "Интервал: {n} мин",
        "about_comments": "Интерфейс GTK4 / libadwaita для слежения за датамайном War Thunder",
        "g_highlights": "Главное",
        "hl_new": "Новая техника ({n}): {names}",
        "hl_br": "Изменения БР",
        "new_chip": "НОВОЕ {n}",
        "prefs_notify": "Уведомления",
        "prefs_notify_sub": "Когда проанализирован новый коммит",
        "notify_off": "Выключены",
        "notify_vehicles": "Только новая техника",
        "notify_notable": "Значимые коммиты",
        "notify_all": "Каждый коммит",
        "notify_test": "Отправить тестовое уведомление",
        "notify_test_body": "Уведомления работают.",
        "menu_background": "Работать в фоне",
        "menu_quit": "Выйти",
        "prefs_bg_group": "Фоновый режим",
        "prefs_bg": "Продолжать работу в фоне при закрытии окна",
        "prefs_bg_sub": "Новые коммиты по-прежнему проверяются, уведомления приходят. Выход: меню → Выйти.",
        "prefs_autostart": "Запускать при входе (скрыто)",
        "prefs_autostart_sub": "Запускается в фоне, окно не открывается",
        "bg_hint_title": "Работает в фоне",
        "g_hl_images": 'Изображения главного ({n})',
        "search_tip": 'Поиск в этом коммите (Ctrl+F)', "search_placeholder": 'Искать разделы, технику, значения…', "search_results": 'Совпадений: {n}, разделов: {m}', "search_none": 'Ничего не найдено', "search_files": 'Совпавших изменённых файлов: {n} (пути)', "search_other": 'Совпадений в других коммитах: {n}',
        "prefs_hl_only": 'Только главное', "prefs_hl_only_sub": 'Отправлять только главное (новая техника, изменения БР, предзаказы…) коротким сообщением; коммиты без главного не отправляются', "discord_no_hl": 'В этом коммите нет главного: в Discord ничего не отправлено',
        "part": "Часть {n}", "sections_range": "Разделы {a}–{b} из {n}", "show_more": "Показать ещё {n}",
        "tray_show": "Показать окно", "tray_check": "Проверить новые коммиты",
        "bg_hint_body": "Уведомления о новых коммитах продолжат приходить. Чтобы выйти полностью, выберите в меню «Выйти».",
        "about_thanks": "Данные и благодарности",
        "about_gaijin": "Не связано с Gaijin Entertainment и не одобрено ею. War Thunder — товарный знак Gaijin Entertainment.",
        "prefs_attach": "Прикреплять изображения игры", "prefs_attach_sub": "Добавляет новые / изменённые изображения игры (рисунки техники, иконки…) к сообщениям Discord. Выключите, чтобы отправлять только текст", "prefs_png": "Отправлять хайлайты картинкой PNG", "prefs_png_sub": "Вместо эмбедов: одна картинка со всеми карточками (изображения следом). Если хайлайтов нет, отправляются эмбеды", "prefs_token": "Токен GitHub",
        "prefs_token_sub": "Увеличивает лимит API с 60 до 5000 запросов в час (права не нужны)",
        "token_saved": "Токен сохранён",
        "token_cleared": "Токен удалён",
        "prefs_cats": "Категории уведомлений",
        "prefs_cats_sub": "Уведомлять только об отмеченных типах изменений",
        "cat_vehicles": "Новая техника",
        "cat_br": "Изменения БР",
        "cat_images": "Изображения и камуфляжи",
        "cat_economy": "Экономика",
        "cat_weapons": "Вооружение и наборы",
        "cat_sounds": "Звуки",
        "cat_texts": "Тексты и награды",
        "cat_other": "Всё остальное",
        "net_rate_limit": "Достигнут лимит запросов GitHub, повтор через ~{minutes} мин. Добавьте токен GitHub в настройках, чтобы поднять лимит с 60 до 5000 запросов в час",
        "net_auth": "GitHub отклонил токен: проверьте его в Настройки → Токен GitHub"
    },
    "de": {
        "v_dev": "Dev",
        "v_wip": "WiP live",
        "v_reg": "Regular live",
        "v_tip": "Spielversionen (dev = Datamine, live = War-Thunder-Live-Version)",
        "app_title": "WT Datamine Watch",
        "commits": "Commits",
        "pause_tip": "Überwachung pausieren / fortsetzen",
        "refresh_tip": "Jetzt nach neuen Commits suchen (erzwingt die Erkennung ohne den nächsten Zyklus abzuwarten)",
        "analyse_tip": "Commit analysieren…",
        "menu_tip": "Hauptmenü",
        "menu_prefs": "Einstellungen",
        "menu_about": "Info",
        "hide_empty": "Commits ohne Inhalt ausblenden",
        "hide_empty_sub": "Nur-Version- und unwichtige Commits",
        "pick_commit": "Commit auswählen",
        "empty_title": "Kein Commit ausgewählt",
        "empty_desc": "Wähle einen Commit aus der Liste oder analysiere einen per SHA.",
        "loading": "Analysiere…",
        "hl_all_png": "Alles als PNG-Datei speichern…", "prefs_update": "Nach Updates suchen", "prefs_update_sub": "Benachrichtigen, wenn auf GitHub eine neue Version erscheint", "update_available": "Neue Version {v} verfügbar", "update_open": "Herunterladen", "ver_notif_title": "Neue Spielversion", "prefs_ver_notif": "Versionswechsel melden", "prefs_ver_notif_sub": "Dev, WiP live und Regular live (Discord: nur Live-Versionen)",
        "hl_export": "Exportieren", "hl_all_md": "Alles als Markdown kopieren", "hl_all_img": "Alles als ein Bild kopieren", "hl_all_md_copied": "Highlights kopiert",
        "prefs_test": "Testnachricht senden", "prefs_test_sub": "Sendet ein Beispiel (alle Kategorien und ein Bild), um Webhook und Layout zu prüfen", "prefs_test_btn": "Senden", "test_ok": "Testnachricht an Discord gesendet", "test_fail": "Die Testnachricht ist fehlgeschlagen", "test_nohook": "Zuerst den Webhook einrichten",
        "net_offline": "Keine Verbindung zu GitHub", "net_timeout": "GitHub antwortet nicht (Zeitüberschreitung)", "net_webhook": "Discord-Webhook-Fehler ({code}): URL in den Einstellungen prüfen",
        "hl_copy_md": "Als Markdown kopieren", "hl_copy_img": "Als Bild kopieren", "hl_md_copied": "Highlight kopiert", "hl_img_copied": "Bild kopiert", "hl_img_fail": "Bild konnte nicht erstellt werden",
        "p_fetch": "Commit wird geladen", "p_files": "Dateiliste (Seite {page})", "p_diffs": "Diffs werden rekonstruiert {n}/{total}", "p_shop": "Shop wird gelesen", "p_classify": "Änderungen werden eingeordnet", "p_build": "Analyse wird erstellt", "p_finish": "Abschluss",
        "discord": "Discord",
        "discord_tip": "Diese Analyse an Discord senden",
        "discord_nohook": "Discord-Webhook nicht konfiguriert (Einstellungen)",
        "copy_tip": "Als Markdown kopieren",
        "open_tip": "Auf GitHub öffnen",
        "loading_list": "Lade Commits…",
        "list_fail": "Commits konnten nicht geladen werden (API-Limit? GITHUB_TOKEN setzen).",
        "analysis_fail": "Analyse fehlgeschlagen (Netzwerk oder API-Limit).",
        "not_found": "Commit nicht gefunden.",
        "chip_version": "VERSION",
        "chip_nothing": "NICHTS",
        "chip_sections_1": "{n} Abschnitt",
        "chip_sections_n": "{n} Abschnitte",
        "g_version": "Nur Version",
        "version_only_title": "Dieser Commit ändert nur die Versionsdatei",
        "version_only_sub": "es wird keine Meldung gesendet",
        "g_files": "Geänderte Dateien nach Kategorie",
        "n_files": "{n} Datei(en)",
        "g_new": "Neue Fahrzeuge",
        "g_br": "BR-Bericht",
        "g_revert": "Revert erkannt",
        "more": "+{n} weitere",
        "g_images": "Geänderte Bilder ({n})",
        "img_loading": "Bilder werden geladen…",
        "img_none": "Es konnte kein Bild geladen werden",
        "more_sections": "{n} weitere Abschnitte nicht angezeigt (DATAMINE_MAX_SECTIONS)",
        "nothing_title": "Nichts Auffälliges in diesem Commit",
        "nothing_sub": "{n} Datei(en), keine passt zu den überwachten Mustern",
        "md_copied": "Markdown kopiert",
        "discord_ok": "An Discord gesendet",
        "discord_fail": "Senden an Discord fehlgeschlagen",
        "dlg_analyse_head": "Commit analysieren",
        "dlg_analyse_body": "SHA (kurz oder vollständig) oder Commit-URL einfügen.",
        "dlg_placeholder": "SHA oder GitHub-Commit-URL",
        "cancel": "Abbrechen",
        "analyse": "Analysieren",
        "bad_ref": "Das ist weder ein Commit-SHA noch eine URL.",
        "watch_on": "Überwachung aktiv",
        "watch_off": "Pausiert",
        "watch_on_toast": "Überwachung fortgesetzt",
        "watch_off_toast": "Überwachung pausiert",
        "last_poll": "letzte Abfrage {t}",
        "disc_on": "Discord konfiguriert",
        "disc_off": "Discord nicht konfiguriert",
        "poll_fail": "Commits konnten nicht geladen werden.",
        "new_commit": "Neuer Commit: {m}",
        "notif_title": "Neuer Datamine-Commit: {m}",
        "prefs_title": "Einstellungen",
        "prefs_general": "Allgemein",
        "prefs_lang": "Sprache",
        "prefs_lang_sub": "Sprache der Oberfläche (Analysetexte bleiben englisch)",
        "prefs_watch": "Überwachung",
        "prefs_interval": "Synchronisierungsintervall",
        "prefs_interval_sub": "In Minuten (ersetzt DATAMINE_POLL_INTERVAL)",
        "prefs_discord": "Discord-Webhook",
        "prefs_discord_on": "Konfiguriert",
        "prefs_discord_off": "Nicht konfiguriert",
        "prefs_discord_sub": "Eigene Webhook-URL einfügen; leer = DATAMINE_DISCORD_WEBHOOK_URL verwenden",
        "prefs_webhook": "Discord-Webhook-URL",
        "webhook_bad": "Ungültige Discord-Webhook-URL.",
        "webhook_saved": "Discord-Webhook gespeichert",
        "webhook_cleared": "Eigener Webhook entfernt",
        "interval_saved": "Intervall: {n} Min.",
        "about_comments": "GTK4-/libadwaita-Oberfläche für den War-Thunder-Datamine-Watcher",
        "g_highlights": "Wichtigste",
        "hl_new": "{n} neue(s) Fahrzeug(e): {names}",
        "hl_br": "BR-Änderungen",
        "new_chip": "NEU {n}",
        "prefs_notify": "Benachrichtigungen",
        "prefs_notify_sub": "Wenn ein neuer Commit analysiert wurde",
        "notify_off": "Aus",
        "notify_vehicles": "Nur neue Fahrzeuge",
        "notify_notable": "Relevante Commits",
        "notify_all": "Jeder Commit",
        "notify_test": "Testbenachrichtigung senden",
        "notify_test_body": "Benachrichtigungen funktionieren.",
        "menu_background": "Im Hintergrund weiterlaufen",
        "menu_quit": "Beenden",
        "prefs_bg_group": "Hintergrund",
        "prefs_bg": "Beim Schließen des Fensters im Hintergrund weiterlaufen",
        "prefs_bg_sub": "Neue Commits werden weiter geprüft und gemeldet. Zum Beenden: Menü → Beenden.",
        "prefs_autostart": "Beim Anmelden starten (versteckt)",
        "prefs_autostart_sub": "Startet im Hintergrund, ohne das Fenster zu öffnen",
        "bg_hint_title": "Läuft weiter im Hintergrund",
        "g_hl_images": 'Highlight-Bilder ({n})',
        "search_tip": 'In diesem Commit suchen (Ctrl+F)', "search_placeholder": 'Abschnitte, Fahrzeuge, Werte suchen…', "search_results": '{n} Treffer in {m} Abschnitten', "search_none": 'Keine Treffer', "search_files": '{n} geänderte Dateien passen (Pfade)', "search_other": '{n} weitere Commits passen',
        "prefs_hl_only": 'Nur Highlights', "prefs_hl_only_sub": 'Nur die Highlights (neue Fahrzeuge, BR-Änderungen, Vorbestellungen…) als kurze Nachricht senden; Commits ohne Highlights werden nicht gesendet', "discord_no_hl": 'Keine Highlights in diesem Commit: nichts an Discord gesendet',
        "part": "Teil {n}", "sections_range": "Abschnitte {a}–{b} von {n}", "show_more": "{n} weitere anzeigen",
        "tray_show": "Fenster anzeigen", "tray_check": "Nach neuen Commits suchen",
        "bg_hint_body": "Neue Commits lösen weiterhin Benachrichtigungen aus. Zum vollständigen Beenden im Menü „Beenden“ wählen.",
        "about_thanks": "Daten & Dank",
        "about_gaijin": "Nicht mit Gaijin Entertainment verbunden und nicht von ihr unterstützt. War Thunder ist eine Marke von Gaijin Entertainment.",
        "prefs_attach": "Spielbilder anhängen", "prefs_attach_sub": "Fügt neue / geänderte Spielbilder (Fahrzeuggrafiken, Symbole…) den Discord-Nachrichten hinzu. Ausschalten, um nur Text zu senden", "prefs_png": "Highlights als PNG-Bild senden", "prefs_png_sub": "Statt Embeds: ein Bild mit allen Highlight-Karten (die Bilder folgen). Ohne Highlights werden Embeds gesendet", "prefs_token": "GitHub-Token",
        "prefs_token_sub": "Hebt das API-Limit von 60 auf 5000 Anfragen/Stunde (keine Berechtigung nötig)",
        "token_saved": "Token gespeichert",
        "token_cleared": "Token entfernt",
        "prefs_cats": "Benachrichtigungskategorien",
        "prefs_cats_sub": "Nur über die angehakten Änderungsarten benachrichtigen",
        "cat_vehicles": "Neue Fahrzeuge",
        "cat_br": "BR-Änderungen",
        "cat_images": "Bilder & Tarnungen",
        "cat_economy": "Wirtschaft",
        "cat_weapons": "Waffen & Beladungen",
        "cat_sounds": "Sounds",
        "cat_texts": "Texte & Freischaltungen",
        "cat_other": "Alles andere",
        "net_rate_limit": "GitHub-Anfragelimit erreicht, erneuter Versuch in etwa {minutes} Min. Trage in den Einstellungen einen GitHub-Token ein, um von 60 auf 5000 Anfragen/Stunde zu erhöhen",
        "net_auth": "GitHub hat den Token abgelehnt: prüfe ihn unter Einstellungen → GitHub-Token"
    },
}


def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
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
    if _notify_mode == "off":
        return False
    if not wt.matches_categories(res["details"], enabled_categories()):
        return False
    if _notify_mode == "all":
        return True
    if _notify_mode == "vehicles":
        return bool(parse_new_vehicles(res["details"].get("__new__")))
    return bool(res["interesting"] and not res["version_only"])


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

    def set_result(self, res: dict | None):
        self.result = res
        if not res:
            return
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
            self.chip.set_label(tr("chip_sections_1" if n == 1 else "chip_sections_n", n=n))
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
        self.state = wt.load_state()
        self.last_poll = None
        self.lock = threading.Lock()

        self._groups: list = []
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
        act = Gio.SimpleAction.new("search", None)
        act.connect("activate", lambda *_: self._focus_search())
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
        if self.listbox.get_selected_row() is None and commits:
            self.listbox.select_row(self.rows[commits[0]["sha"]])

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

    def _loading(self, sha):
        self._loading_sha = sha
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
        sel = self.listbox.get_selected_row()
        if (sel and sel.commit["sha"] == sha) or (self.current and self.current["commit"]["sha"] == sha) or sel is None:
            self._render(res)

    def _render(self, res: dict):
        self.current = res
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
