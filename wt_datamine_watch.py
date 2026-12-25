#!/usr/bin/env python3
"""
wt_datamine_watch.py — Watches the gszabi99/War-Thunder-Datamine GitHub repo
for new commits and reports detected content (vehicles, weapons, shop entries,
BATTLE RATING changes, localization hints, NEW IMAGES) both in the terminal
(Discord-embed style) and to a Discord webhook.

SETUP — Discord webhook:
    Add this line to ~/.config/wt-datamines/.env (and do NOT commit that file):
        DATAMINE_DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...

All changed images (*.jpg/.png/.webp/.dds, added AND modified) are downloaded
to ~/.local/share/wt-datamines/pics/<commit-sha>/ and the first ones are
attached to the Discord alert (max 3 files, 8 MB total).

Anti-duplicate: every commit already sent to Discord is recorded in the state
file ("alerted" ledger). Replays (aborted runs, moved anchor, deep backlogs)
will never re-send an embed twice.

SHOP ENTRY DETAILS (2026-11):
    For wpcost.blkx / shop.blkx the script now downloads the unified diff
    ("patch") of the file from the GitHub API and parses it per entry:
      + vehicle_name  -> NEW shop entry (with country, rank, event, gift, cost...)
      - vehicle_name  -> REMOVED from the shop
      ~ vehicle_name  -> MODIFIED (changed attributes shown as key: old->new)
    If GitHub omits the patch (huge diffs), a note is shown instead.

BATTLE RATING CHANGES (2026-11):
    The BR of a vehicle is stored in wpcost.blkx as economicRank*
    (BR = economicRank / 3 + 1, e.g. 26 -> 9.7, 27 -> 10.0). Any change of
    economicRankArcade / Historical / Simulation is shown as old -> new BR
    (AB / RB / SB) in a dedicated "BR CHANGES" section (terminal + Discord).
    FALLBACK: if GitHub omits the patch of wpcost (huge update commits), the
    script downloads wpcost at the commit AND at its parent (raw.githubusercontent,
    not counted in the API rate limit) and compares both versions entry by entry.

STRONGLY RECOMMENDED — GitHub token (a version-bump backlog burns the
anonymous 60 req/h limit in one run):
    export GITHUB_TOKEN=ghp_xxx    # 5000 req/h

Usage:
    python wt_datamine_watch.py            # single poll (ideal for cron)
    python wt_datamine_watch.py --loop     # continuous mode, polls every POLL_INTERVAL seconds
    python wt_datamine_watch.py --install-cron [MIN]  # add a crontab entry (default every 15 min)
    python wt_datamine_watch.py --cron-status         # show the entry + log state
    python wt_datamine_watch.py --uninstall-cron      # remove the entry
    python wt_datamine_watch.py --cron                # what cron runs: 1 poll, lock + log (not for manual use)
    python wt_datamine_watch.py --no-download   # disable local image download
    python wt_datamine_watch.py --terminal-only # skip Discord webhook
    python wt_datamine_watch.py --forget-ledger  # reset the dedup ledger (re-send everything)
    python wt_datamine_watch.py --commit <sha|url> [--dump] [--discord]
                                                 # analyse ONE commit now; --dump saves the raw commit
                                                 # (files + patches) to ~/.local/share/wt-datamines/dumps/<sha8>.json

Dependencies (Arch/CachyOS):
    sudo pacman -S python-requests

Optional:
    export DATAMINE_POLL_INTERVAL=900
    export DATAMINE_PICS_DIR=/custom/path   # default: ~/.local/share/wt-datamines/pics
"""

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path

import requests

# --------------------------------------------------------------------------- #
# Configuration                                                               #
# --------------------------------------------------------------------------- #

__version__ = "1.5.32"   # single source of truth: GUI, --version and releases (see CHANGELOG.md)

REPO = "gszabi99/War-Thunder-Datamine"
BRANCH = "master"
API_BASE = f"https://api.github.com/repos/{REPO}"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
REPO_URL = f"https://github.com/{REPO}"

# Where the app keeps its files (XDG base directories):
#   config  ~/.config/wt-datamines/       config.json (GUI settings), .env
#   data    ~/.local/share/wt-datamines/  pics/ (downloaded images), dumps/ (raw commits)
#   state   ~/.local/state/wt-datamines/  last_sha.json (last commit + dedup ledger), watch.log
#   cache   ~/.cache/wt-datamines/        repo/ (local git clone), history.json (analysed commits)
APP_DIRNAME = "wt-datamines"


def _xdg(var: str, default: str) -> Path:
    base = os.environ.get(var)
    return (Path(base) if base and os.path.isabs(base) else Path.home() / default) / APP_DIRNAME


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config")
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share")
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state")
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache")
LEGACY_DIRS = (Path.home() / "PixtoMonitor",)     # old layout, still read (.env) and migrated


def legacy_moves() -> list:
    """[(old, new)] files and folders of the previous layouts that belong in the XDG folders now."""
    h, cfg = Path.home(), Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    out = [(cfg / "wt_datamine_gui.json", CONFIG_DIR / "config.json"),
           (cache / "wt_datamine_last_sha.json", STATE_DIR / "last_sha.json"),
           (cache / "wt_datamine" / "repo", CACHE_DIR / "repo")]
    for d in LEGACY_DIRS:
        out += [(d / ".env", CONFIG_DIR / ".env"), (d / "wt_pics", DATA_DIR / "pics"),
                (d / "datamine_dumps", DATA_DIR / "dumps"), (d / "logs" / "wt_datamine_watch.log", STATE_DIR / "watch.log")]
    return out


def migrate_legacy_paths(moves: list | None = None) -> list:
    """Move what exists at an old location to the new one (never overwrites). Returns the moves done."""
    import shutil
    done = []
    for old, new in moves if moves is not None else legacy_moves():
        try:
            if old.exists() and not new.exists():
                new.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(new))
                done.append((old, new))
        except OSError:
            pass
    return done


# Load .env FIRST so GITHUB_TOKEN / webhooks are visible everywhere below.


def load_env_file() -> None:
    """Load KEY=VALUE pairs from the config folder's .env, then ~/.env (no override)."""
    for candidate in (CONFIG_DIR / ".env", Path.home() / ".env", *(d / ".env" for d in LEGACY_DIRS)):
        if not candidate.exists():
            continue
        try:
            for raw in candidate.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip().strip('"').strip("'")
                os.environ.setdefault(key, value)
        except OSError:
            pass


load_env_file()

# Webhook from environment / .env only — never hardcode it here (public repo!).
DISCORD_WEBHOOK_URL = os.getenv("DATAMINE_DISCORD_WEBHOOK_URL", "")
# Send only the "Highlights" (compact embed, no file lists / images / full analysis) to the webhook.
DISCORD_MAX_MESSAGES = 6                  # a normal-mode alert never floods the channel with more messages
DISCORD_FILE_MAX = 8 * 1024 * 1024        # attachments stay well under Discord's file size limit
UI_LANG = "en"                    # language of the person (set by the GUI): highlights are shown / posted in it

# Fixed phrases of the highlights, English -> other languages. The analysis itself stays in English (stable for
# categories, tests and exports); only what is DISPLAYED or posted is translated, longest phrase first.
HL_TEXT = {
    "fr": {
        "Submarine switch (is_subs_play) removed from the missions: ": "Interrupteur sous-marins (is_subs_play) retiré des missions : ",
        "Submarines spawn at periscope depth: ": "Les sous-marins apparaissent à l'immersion périscopique : ",
        "BR penalties changed on ": "Pénalités de BR modifiées sur ", "Sound changed in ": "Son modifié dans ",
        "Weapons rebalanced: ": "Armes rééquilibrées : ", "Reworked vehicles: ": "Véhicules retravaillés : ",
        "Aircraft features: ": "Caractéristiques des avions : ", "Gun / ammo changes: ": "Armes / munitions modifiées : ",
        "Loadout changes: ": "Chargements modifiés : ", "New loadouts: ": "Nouveaux chargements : ",
        "Removed loadouts: ": "Chargements retirés : ", "New weapons: ": "Nouvelles armes : ",
        "New infantry: ": "Nouvelle infanterie : ", "New event text: ": "Nouveau texte d'événement : ",
        "New trophy: ": "Nouveau trophée : ", "New images: ": "Nouvelles images : ", "New texts: ": "Nouveaux textes : ",
        "Tech tree: ": "Arbre technologique : ", "Economy: ": "Économie : ", "Mission: ": "Mission : ",
        "Removed: ": "Retiré : ", "Unusual vehicle": "Véhicule inhabituel",
        "updated vehicle art (tech tree / statcard)": "art de véhicule mis à jour (arbre / fiche)",
        "vehicle art (": "art de véhicule (", "files each: icon / tech tree / statcard": "fichiers chacun : icône / arbre / fiche",
        "file each": "fichier chacun", "profile frames: ": "cadres de profil : ", " frames ": " images ",
        "modifications — removed: ": "modifications — retirées : ", "added: ": "ajoutées : ",
        "requirements changed: ": "prérequis modifiés : ", "removed: ": "retirées : ",
        "damage model": "modèle de dégâts", "optics / sensors": "optiques / capteurs",
        "chassis / transmission": "châssis / transmission", "weapons / loadouts": "armes / chargements",
        "automatic bay doors removed": "soutes automatiques retirées", " enabled": " activé", " disabled": " désactivé",
        "targets removed": "objectifs retirés", " loadouts changed": " chargements modifiés",
        " loadout changed": " chargement modifié", "weapons / pylons changed": "armes / pylônes modifiés",
        "reworked (": "retravaillée (", "new camouflages for": "nouveaux camouflages pour",
        "new camouflage for": "nouveau camouflage pour", " — free": " — gratuit", " — not sold for GE": " — non vendu en GE",
        " GE each": " GE chacun", " vehicles changed": " véhicules modifiés", " vehicle changed": " véhicule modifié",
        "tier ": "rang ", "release ": "sortie ", "premium: ": "premium : ", "avg ": "moy. ",
    },
    "it": {
        "Submarine switch (is_subs_play) removed from the missions: ": "Interruttore sottomarini (is_subs_play) rimosso dalle missioni: ",
        "Submarines spawn at periscope depth: ": "I sottomarini compaiono a quota periscopica: ",
        "BR penalties changed on ": "Penalità di BR modificate su ", "Sound changed in ": "Suono modificato in ",
        "Weapons rebalanced: ": "Armi ribilanciate: ", "Reworked vehicles: ": "Veicoli rielaborati: ",
        "Aircraft features: ": "Caratteristiche degli aerei: ", "Gun / ammo changes: ": "Armi / munizioni modificate: ",
        "Loadout changes: ": "Configurazioni modificate: ", "New loadouts: ": "Nuove configurazioni: ",
        "Removed loadouts: ": "Configurazioni rimosse: ", "New weapons: ": "Nuove armi: ",
        "New infantry: ": "Nuova fanteria: ", "New event text: ": "Nuovo testo evento: ",
        "New trophy: ": "Nuovo trofeo: ", "New images: ": "Nuove immagini: ", "New texts: ": "Nuovi testi: ",
        "Tech tree: ": "Albero tecnologico: ", "Economy: ": "Economia: ", "Mission: ": "Missione: ",
        "Removed: ": "Rimosso: ", "Unusual vehicle": "Veicolo insolito",
        "updated vehicle art (tech tree / statcard)": "grafica veicolo aggiornata (albero / scheda)",
        "vehicle art (": "grafica veicolo (", "files each: icon / tech tree / statcard": "file ciascuno: icona / albero / scheda",
        "file each": "file ciascuno", "profile frames: ": "cornici profilo: ", " frames ": " immagini ",
        "modifications — removed: ": "modifiche — rimosse: ", "added: ": "aggiunte: ",
        "requirements changed: ": "requisiti modificati: ", "removed: ": "rimosse: ",
        "damage model": "modello di danno", "optics / sensors": "ottiche / sensori",
        "chassis / transmission": "scafo / trasmissione", "weapons / loadouts": "armi / configurazioni",
        "automatic bay doors removed": "portelli automatici rimossi", " enabled": " attivato", " disabled": " disattivato",
        "targets removed": "obiettivi rimossi", " loadouts changed": " configurazioni modificate",
        " loadout changed": " configurazione modificata", "weapons / pylons changed": "armi / piloni modificati",
        "reworked (": "rielaborata (", "new camouflages for": "nuove mimetiche per",
        "new camouflage for": "nuova mimetica per", " — free": " — gratis", " — not sold for GE": " — non in vendita in GE",
        " GE each": " GE ciascuna", " vehicles changed": " veicoli modificati", " vehicle changed": " veicolo modificato",
        "tier ": "rango ", "release ": "uscita ", "premium: ": "premium: ", "avg ": "media ",
    },
    "es": {
        "Submarine switch (is_subs_play) removed from the missions: ": "Interruptor de submarinos (is_subs_play) eliminado de las misiones: ",
        "Submarines spawn at periscope depth: ": "Los submarinos aparecen a profundidad de periscopio: ",
        "BR penalties changed on ": "Penalizaciones de BR cambiadas en ", "Sound changed in ": "Sonido cambiado en ",
        "Weapons rebalanced: ": "Armas reequilibradas: ", "Reworked vehicles: ": "Vehículos reelaborados: ",
        "Aircraft features: ": "Características de los aviones: ", "Gun / ammo changes: ": "Armas / munición modificadas: ",
        "Loadout changes: ": "Configuraciones modificadas: ", "New loadouts: ": "Nuevas configuraciones: ",
        "Removed loadouts: ": "Configuraciones eliminadas: ", "New weapons: ": "Armas nuevas: ",
        "New infantry: ": "Infantería nueva: ", "New event text: ": "Nuevo texto de evento: ",
        "New trophy: ": "Nuevo trofeo: ", "New images: ": "Imágenes nuevas: ", "New texts: ": "Textos nuevos: ",
        "Tech tree: ": "Árbol tecnológico: ", "Economy: ": "Economía: ", "Mission: ": "Misión: ",
        "Removed: ": "Eliminado: ", "Unusual vehicle": "Vehículo inusual",
        "updated vehicle art (tech tree / statcard)": "arte de vehículo actualizado (árbol / ficha)",
        "vehicle art (": "arte de vehículo (", "files each: icon / tech tree / statcard": "archivos cada uno: icono / árbol / ficha",
        "file each": "archivo cada uno", "profile frames: ": "marcos de perfil: ", " frames ": " imágenes ",
        "modifications — removed: ": "modificaciones — eliminadas: ", "added: ": "añadidas: ",
        "requirements changed: ": "requisitos cambiados: ", "removed: ": "eliminadas: ",
        "damage model": "modelo de daños", "optics / sensors": "ópticas / sensores",
        "chassis / transmission": "chasis / transmisión", "weapons / loadouts": "armas / configuraciones",
        "automatic bay doors removed": "compuertas automáticas eliminadas", " enabled": " activado", " disabled": " desactivado",
        "targets removed": "objetivos eliminados", " loadouts changed": " configuraciones modificadas",
        " loadout changed": " configuración modificada", "weapons / pylons changed": "armas / pilones modificados",
        "reworked (": "reelaborada (", "new camouflages for": "nuevos camuflajes para",
        "new camouflage for": "nuevo camuflaje para", " — free": " — gratis", " — not sold for GE": " — no se vende en GE",
        " GE each": " GE cada uno", " vehicles changed": " vehículos modificados", " vehicle changed": " vehículo modificado",
        "tier ": "rango ", "release ": "salida ", "premium: ": "premium: ", "avg ": "media ",
    },
    "de": {
        "Submarine switch (is_subs_play) removed from the missions: ": "U-Boot-Schalter (is_subs_play) aus den Missionen entfernt: ",
        "Submarines spawn at periscope depth: ": "U-Boote erscheinen auf Sehrohrtiefe: ",
        "BR penalties changed on ": "BR-Strafen geändert bei ", "Sound changed in ": "Sound geändert in ",
        "Weapons rebalanced: ": "Waffen neu ausbalanciert: ", "Reworked vehicles: ": "Überarbeitete Fahrzeuge: ",
        "Aircraft features: ": "Flugzeugmerkmale: ", "Gun / ammo changes: ": "Waffen- / Munitionsänderungen: ",
        "Loadout changes: ": "Beladungsänderungen: ", "New loadouts: ": "Neue Beladungen: ",
        "Removed loadouts: ": "Entfernte Beladungen: ", "New weapons: ": "Neue Waffen: ",
        "New infantry: ": "Neue Infanterie: ", "New event text: ": "Neuer Eventtext: ",
        "New trophy: ": "Neue Trophäe: ", "New images: ": "Neue Bilder: ", "New texts: ": "Neue Texte: ",
        "Tech tree: ": "Technologiebaum: ", "Economy: ": "Wirtschaft: ", "Mission: ": "Mission: ",
        "Removed: ": "Entfernt: ", "Unusual vehicle": "Ungewöhnliches Fahrzeug",
        "updated vehicle art (tech tree / statcard)": "aktualisierte Fahrzeuggrafik (Baum / Karte)",
        "vehicle art (": "Fahrzeuggrafik (", "files each: icon / tech tree / statcard": "Dateien je: Symbol / Baum / Karte",
        "file each": "Datei je", "profile frames: ": "Profilrahmen: ", " frames ": " Bilder ",
        "modifications — removed: ": "Modifikationen — entfernt: ", "added: ": "hinzugefügt: ",
        "requirements changed: ": "Voraussetzungen geändert: ", "removed: ": "entfernt: ",
        "damage model": "Schadensmodell", "optics / sensors": "Optik / Sensoren",
        "chassis / transmission": "Fahrwerk / Getriebe", "weapons / loadouts": "Waffen / Beladungen",
        "automatic bay doors removed": "automatische Bombenschachttüren entfernt", " enabled": " aktiviert", " disabled": " deaktiviert",
        "targets removed": "Ziele entfernt", " loadouts changed": " Beladungen geändert",
        " loadout changed": " Beladung geändert", "weapons / pylons changed": "Waffen / Pylonen geändert",
        "reworked (": "überarbeitet (", "new camouflages for": "neue Tarnungen für",
        "new camouflage for": "neue Tarnung für", " — free": " — kostenlos", " — not sold for GE": " — nicht für GE erhältlich",
        " GE each": " GE je", " vehicles changed": " Fahrzeuge geändert", " vehicle changed": " Fahrzeug geändert",
        "tier ": "Rang ", "release ": "Release ", "premium: ": "Premium: ", "avg ": "Ø ",
    },
    "ru": {
        "Submarine switch (is_subs_play) removed from the missions: ": "Переключатель подлодок (is_subs_play) удалён из миссий: ",
        "Submarines spawn at periscope depth: ": "Подлодки появляются на перископной глубине: ",
        "BR penalties changed on ": "Штрафы БР изменены на ", "Sound changed in ": "Звук изменён в ",
        "Weapons rebalanced: ": "Баланс вооружения изменён: ", "Reworked vehicles: ": "Переработанная техника: ",
        "Aircraft features: ": "Особенности самолётов: ", "Gun / ammo changes: ": "Изменения орудий / боезапаса: ",
        "Loadout changes: ": "Изменения вооружения: ", "New loadouts: ": "Новые наборы вооружения: ",
        "Removed loadouts: ": "Удалённые наборы вооружения: ", "New weapons: ": "Новое вооружение: ",
        "New infantry: ": "Новая пехота: ", "New event text: ": "Новый текст события: ",
        "New trophy: ": "Новый трофей: ", "New images: ": "Новые изображения: ", "New texts: ": "Новые тексты: ",
        "Tech tree: ": "Дерево исследований: ", "Economy: ": "Экономика: ", "Mission: ": "Миссия: ",
        "Removed: ": "Удалено: ", "Unusual vehicle": "Необычная техника",
        "updated vehicle art (tech tree / statcard)": "обновлены изображения техники (дерево / карточка)",
        "vehicle art (": "изображения техники (", "files each: icon / tech tree / statcard": "файлов у каждой: иконка / дерево / карточка",
        "file each": "файл у каждой", "profile frames: ": "рамки профиля: ", " frames ": " кадров ",
        "modifications — removed: ": "модификации — удалены: ", "added: ": "добавлены: ",
        "requirements changed: ": "изменены требования: ", "removed: ": "удалены: ",
        "damage model": "модель повреждений", "optics / sensors": "оптика / датчики",
        "chassis / transmission": "ходовая / трансмиссия", "weapons / loadouts": "вооружение / наборы",
        "automatic bay doors removed": "автоматические бомболюки удалены", " enabled": " включено", " disabled": " отключено",
        "targets removed": "целей удалено", " loadouts changed": " наборов изменено",
        " loadout changed": " набор изменён", "weapons / pylons changed": "вооружение / пилоны изменены",
        "reworked (": "переработано (", "new camouflages for": "новые камуфляжи для",
        "new camouflage for": "новый камуфляж для", " — free": " — бесплатно", " — not sold for GE": " — не продаётся за GE",
        " GE each": " GE каждый", " vehicles changed": " ед. техники изменено", " vehicle changed": " ед. техники изменена",
        "tier ": "ранг ", "release ": "выход ", "premium: ": "премиум: ", "avg ": "ср. ",
    },
}


_NEW_HL = {
    "fr": {"Tech tree requirements (vehicles to buy before the next tier unlocks): ": "Prérequis de l'arbre (véhicules à acheter avant de débloquer le rang suivant) : ",
           "Active protection added: ": "Protection active ajoutée : ", "Flight model: ": "Modèle de vol : ",
           "Naval features: ": "Équipements navals : ", "Sensors: ": "Capteurs : ", "Mission areas: ": "Zones de mission : ",
           "areas renamed / repositioned": "zones renommées / déplacées", "smoke screen added": "écran de fumée ajouté",
           "damage control added": "contrôle des avaries ajouté", "wing geometry": "géométrie des ailes",
           "drag / lift": "traînée / portance", "fuel tanks": "réservoirs", "range tables reworked": "tables de portée retravaillées",
           "in their detection lists": "dans leurs listes de détection", "sensors list": "capteurs listent",
           "a band enabled on": "une bande activée sur", " sensors": " capteurs", "biggest: ": "plus gros écarts : ",
           "research cost (RP)": "coût de recherche (RP)", "purchase cost (SL)": "coût d'achat (SL)"},
    "de": {"Tech tree requirements (vehicles to buy before the next tier unlocks): ": "Baum-Voraussetzungen (vor der nächsten Stufe zu kaufende Fahrzeuge): ",
           "Active protection added: ": "Aktivschutz hinzugefügt: ", "Flight model: ": "Flugmodell: ",
           "Naval features: ": "Marineausstattung: ", "Sensors: ": "Sensoren: ", "Mission areas: ": "Missionsbereiche: ",
           "areas renamed / repositioned": "Bereiche umbenannt / verschoben", "smoke screen added": "Nebelwand hinzugefügt",
           "damage control added": "Schadenskontrolle hinzugefügt", "wing geometry": "Flügelgeometrie",
           "drag / lift": "Widerstand / Auftrieb", "fuel tanks": "Treibstofftanks", "range tables reworked": "Reichweitentabellen überarbeitet",
           "in their detection lists": "in ihren Erkennungslisten", "sensors list": "Sensoren führen",
           "a band enabled on": "ein Band aktiviert bei", " sensors": " Sensoren", "biggest: ": "größte Änderungen: ",
           "research cost (RP)": "Forschungskosten (RP)", "purchase cost (SL)": "Kaufpreis (SL)"},
    "es": {"Tech tree requirements (vehicles to buy before the next tier unlocks): ": "Requisitos del árbol (vehículos a comprar antes del siguiente rango): ",
           "Active protection added: ": "Protección activa añadida: ", "Flight model: ": "Modelo de vuelo: ",
           "Naval features: ": "Equipamiento naval: ", "Sensors: ": "Sensores: ", "Mission areas: ": "Zonas de misión: ",
           "areas renamed / repositioned": "zonas renombradas / movidas", "smoke screen added": "cortina de humo añadida",
           "damage control added": "control de daños añadido", "wing geometry": "geometría del ala",
           "drag / lift": "resistencia / sustentación", "fuel tanks": "depósitos", "range tables reworked": "tablas de alcance reelaboradas",
           "in their detection lists": "en sus listas de detección", "sensors list": "sensores incluyen",
           "a band enabled on": "una banda activada en", " sensors": " sensores", "biggest: ": "mayores cambios: ",
           "research cost (RP)": "coste de investigación (RP)", "purchase cost (SL)": "coste de compra (SL)"},
    "it": {"Tech tree requirements (vehicles to buy before the next tier unlocks): ": "Requisiti dell'albero (veicoli da acquistare prima del rango successivo): ",
           "Active protection added: ": "Protezione attiva aggiunta: ", "Flight model: ": "Modello di volo: ",
           "Naval features: ": "Dotazioni navali: ", "Sensors: ": "Sensori: ", "Mission areas: ": "Aree di missione: ",
           "areas renamed / repositioned": "aree rinominate / spostate", "smoke screen added": "cortina fumogena aggiunta",
           "damage control added": "controllo danni aggiunto", "wing geometry": "geometria alare",
           "drag / lift": "resistenza / portanza", "fuel tanks": "serbatoi", "range tables reworked": "tabelle di gittata rielaborate",
           "in their detection lists": "nelle liste di rilevamento", "sensors list": "sensori elencano",
           "a band enabled on": "una banda attivata su", " sensors": " sensori", "biggest: ": "variazioni maggiori: ",
           "research cost (RP)": "costo di ricerca (RP)", "purchase cost (SL)": "costo d'acquisto (SL)"},
    "ru": {"Tech tree requirements (vehicles to buy before the next tier unlocks): ": "Требования дерева (машины для покупки до следующего ранга): ",
           "Active protection added: ": "Добавлена активная защита: ", "Flight model: ": "Лётная модель: ",
           "Naval features: ": "Корабельное оборудование: ", "Sensors: ": "Датчики: ", "Mission areas: ": "Зоны миссии: ",
           "areas renamed / repositioned": "зон переименовано / перемещено", "smoke screen added": "добавлена дымовая завеса",
           "damage control added": "добавлен контроль повреждений", "wing geometry": "геометрия крыла",
           "drag / lift": "сопротивление / подъёмная сила", "fuel tanks": "топливные баки", "range tables reworked": "таблицы дальности переработаны",
           "in their detection lists": "в списках обнаружения", "sensors list": "датчиков содержат",
           "a band enabled on": "диапазон включён у", " sensors": " датчиков", "biggest: ": "крупнейшие изменения: ",
           "research cost (RP)": "стоимость исследования (RP)", "purchase cost (SL)": "стоимость покупки (SL)"},
}
for _l, _d in _NEW_HL.items():
    HL_TEXT[_l].update(_d)
_MORE_HL = {
    "fr": {"BR penalties: ": "Pénalités de BR : ", "Sensors changed: ": "Capteurs modifiés : ", "Submarine spawns removed from: ": "Spawns de sous-marins retirés de : ", "Airfield settings edited on ": "Réglages des aérodromes modifiés sur ", " maps": " cartes", " weapons (": " armes ("},
    "it": {"BR penalties: ": "Penalità di BR: ", "Sensors changed: ": "Sensori modificati: ", "Submarine spawns removed from: ": "Spawn dei sottomarini rimossi da: ", "Airfield settings edited on ": "Impostazioni degli aeroporti modificate su ", " maps": " mappe", " weapons (": " armi ("},
    "es": {"BR penalties: ": "Penalizaciones de BR: ", "Sensors changed: ": "Sensores modificados: ", "Submarine spawns removed from: ": "Spawns de submarinos eliminados de: ", "Airfield settings edited on ": "Ajustes de aeródromos editados en ", " maps": " mapas", " weapons (": " armas ("},
    "de": {"BR penalties: ": "BR-Strafen: ", "Sensors changed: ": "Sensoren geändert: ", "Submarine spawns removed from: ": "U-Boot-Spawns entfernt aus: ", "Airfield settings edited on ": "Flugplatz-Einstellungen geändert auf ", " maps": " Karten", " weapons (": " Waffen ("},
    "ru": {"BR penalties: ": "Штрафы БР: ", "Sensors changed: ": "Датчики изменены: ", "Submarine spawns removed from: ": "Спавны подлодок убраны с: ", "Airfield settings edited on ": "Настройки аэродромов изменены на ", " maps": " картах", " weapons (": " орудий ("},
}
for _l, _d in _MORE_HL.items():
    HL_TEXT[_l].update(_d)
_MORE2_HL = {
    "fr": {"Anti-air targeting added to the guns of ": "Ciblage anti-aérien ajouté aux armes de ", " ground vehicles / units": " véhicules / unités terrestres", "model / armour data reworked": "données de modèle / blindage retravaillées", "engine power / RPM": "puissance moteur / régime", "empty mass ": "masse à vide "},
    "it": {"Anti-air targeting added to the guns of ": "Puntamento antiaereo aggiunto alle armi di ", " ground vehicles / units": " veicoli / unità terrestri", "model / armour data reworked": "dati di modello / corazza rielaborati", "engine power / RPM": "potenza motore / giri", "empty mass ": "massa a vuoto "},
    "es": {"Anti-air targeting added to the guns of ": "Puntería antiaérea añadida a las armas de ", " ground vehicles / units": " vehículos / unidades terrestres", "model / armour data reworked": "datos de modelo / blindaje reelaborados", "engine power / RPM": "potencia del motor / RPM", "empty mass ": "masa en vacío "},
    "de": {"Anti-air targeting added to the guns of ": "Fliegerabwehr-Zielen hinzugefügt für Waffen von ", " ground vehicles / units": " Bodenfahrzeugen / Einheiten", "model / armour data reworked": "Modell- / Panzerungsdaten überarbeitet", "engine power / RPM": "Motorleistung / Drehzahl", "empty mass ": "Leermasse "},
    "ru": {"Anti-air targeting added to the guns of ": "Добавлено наведение на воздушные цели у оружия ", " ground vehicles / units": " наземных машин / единиц", "model / armour data reworked": "данные модели / брони переработаны", "engine power / RPM": "мощность двигателя / обороты", "empty mass ": "масса пустого "},
}
for _l, _d in _MORE2_HL.items():
    HL_TEXT[_l].update(_d)
_MORE3_HL = {
    "fr": {"Max speed changed (gear ratios): ": "Vitesse max modifiée (rapports de boîte) : ", " — forward ≈ ": " — avant ≈ ", ", reverse ≈ ": ", marche arrière ≈ ", "GNSS launching disabled: ": "Lancement GNSS désactivé : ", "GNSS launching enabled: ": "Lancement GNSS activé : ", "Visual detection changed: ": "Détection visuelle modifiée : ", "base range for a 0 m target ": "portée de base pour une cible de 0 m ", "range per metre of target size ": "portée par mètre de taille de cible ", "below-horizon multiplier ": "multiplicateur sous l'horizon ", "Chaff added to the countermeasure launchers of ": "Paillettes (chaff) ajoutées aux lanceurs de contre-mesures de ", "Chaff removed from the countermeasure launchers of ": "Paillettes (chaff) retirées des lanceurs de contre-mesures de ", "New decal: ": "Nouveau décalque : ", "Mission objects probably moved on: ": "Objets de mission probablement déplacés sur : ", ": time to lose instant detection removed (was ": " : délai de perte de détection instantanée supprimé (valait ", ": airfield sounds disabled (×": " : sons d'aérodrome désactivés (×", "aerodynamic centre (Mach)": "centre aérodynamique (Mach)", "Hidden unless owned or Marketplace is available: ": "Masqué sauf si possédé ou Marketplace disponible : ", "New mission files: ": "Nouveaux fichiers de mission : ", "Camouflage type set to ": "Type de camouflage défini sur ", "New title: ": "Nouveau titre : ", "New profile background: ": "Nouveau fond de profil : ", "max speed with the launcher unfolded ": "vitesse max lanceur déployé ", " spall liners added": "pare-éclats ajoutés", "Radar designation source type set on ": "Type de source de désignation radar défini sur ", "New popup: ": "Nouvelle fenêtre : ", "New banner: ": "Nouvelle bannière : ", "mission reworked (": "mission retravaillée (", " changes)": "modifications)", "player slots raised to ": "Emplacements de joueurs portés à ", " per team": " par équipe", "Nuclear Escalation: nuclear alarm sound added": "Alarme nucléaire ajoutée (Nuclear Escalation)", "BR no longer hidden: ": "BR n'est plus masqué : ", "Night vision enabled in FPV mode: ": "Vision nocturne activée en mode FPV : ", "FPV missile thermal camera added to ": "Caméra thermique FPV ajoutée à ", " aircraft: ": " avions : ", "Drop speed of mines / torpedoes ": "Vitesse de largage des mines / torpilles ", " variants)": " variantes)", "IR brightness multipliers ": "Multiplicateurs de luminosité IR ", " helicopters / aircraft": " hélicoptères / avions", "New camouflages for ": "Nouveaux camouflages pour ", " vehicle: ": " véhicule : ", " vehicles: ": " véhicules : "},
    "it": {"Max speed changed (gear ratios): ": "Velocità max modificata (rapporti del cambio): ", " — forward ≈ ": " — avanti ≈ ", ", reverse ≈ ": ", retromarcia ≈ ", "GNSS launching disabled: ": "Lancio GNSS disattivato: ", "GNSS launching enabled: ": "Lancio GNSS attivato: ", "Visual detection changed: ": "Rilevamento visivo modificato: ", "base range for a 0 m target ": "portata base per un bersaglio da 0 m ", "range per metre of target size ": "portata per metro di dimensione del bersaglio ", "below-horizon multiplier ": "moltiplicatore sotto l'orizzonte ", "Chaff added to the countermeasure launchers of ": "Chaff aggiunti ai lanciatori di contromisure di ", "Chaff removed from the countermeasure launchers of ": "Chaff rimossi dai lanciatori di contromisure di ", "New decal: ": "Nuova decalcomania: ", "Mission objects probably moved on: ": "Oggetti di missione probabilmente spostati su: ", ": time to lose instant detection removed (was ": ": tempo di perdita del rilevamento istantaneo rimosso (era ", ": airfield sounds disabled (×": ": suoni dell'aeroporto disattivati (×", "aerodynamic centre (Mach)": "centro aerodinamico (Mach)", "Hidden unless owned or Marketplace is available: ": "Nascosto se non posseduto o Marketplace disponibile: ", "New mission files: ": "Nuovi file di missione: ", "Camouflage type set to ": "Tipo di mimetica impostato su ", "New title: ": "Nuovo titolo: ", "New profile background: ": "Nuovo sfondo del profilo: ", "max speed with the launcher unfolded ": "velocità max con lanciatore dispiegato ", " spall liners added": "rivestimenti anti-scheggia aggiunti", "Radar designation source type set on ": "Tipo di sorgente di designazione radar impostato su ", "New popup: ": "Nuovo popup: ", "New banner: ": "Nuovo banner: ", "mission reworked (": "missione rielaborata (", " changes)": "modifiche)", "player slots raised to ": "Slot giocatori portati a ", " per team": " per squadra", "Nuclear Escalation: nuclear alarm sound added": "Allarme nucleare aggiunto (Nuclear Escalation)", "BR no longer hidden: ": "BR non più nascosto: ", "Night vision enabled in FPV mode: ": "Visione notturna attivata in modalità FPV: ", "FPV missile thermal camera added to ": "Termocamera FPV aggiunta a ", " aircraft: ": " aerei: ", "Drop speed of mines / torpedoes ": "Velocità di rilascio di mine / siluri ", " variants)": " varianti)", "IR brightness multipliers ": "Moltiplicatori di luminosità IR ", " helicopters / aircraft": " elicotteri / aerei", "New camouflages for ": "Nuove mimetiche per ", " vehicle: ": " veicolo: ", " vehicles: ": " veicoli: "},
    "es": {"Max speed changed (gear ratios): ": "Velocidad máx. modificada (relaciones de marcha): ", " — forward ≈ ": " — adelante ≈ ", ", reverse ≈ ": ", marcha atrás ≈ ", "GNSS launching disabled: ": "Lanzamiento GNSS desactivado: ", "GNSS launching enabled: ": "Lanzamiento GNSS activado: ", "Visual detection changed: ": "Detección visual modificada: ", "base range for a 0 m target ": "alcance base para un objetivo de 0 m ", "range per metre of target size ": "alcance por metro de tamaño del objetivo ", "below-horizon multiplier ": "multiplicador bajo el horizonte ", "Chaff added to the countermeasure launchers of ": "Chaff añadido a los lanzadores de contramedidas de ", "Chaff removed from the countermeasure launchers of ": "Chaff eliminado de los lanzadores de contramedidas de ", "New decal: ": "Nueva calcomanía: ", "Mission objects probably moved on: ": "Objetos de misión probablemente movidos en: ", ": time to lose instant detection removed (was ": ": tiempo de pérdida de detección instantánea eliminado (era ", ": airfield sounds disabled (×": ": sonidos de aeródromo desactivados (×", "aerodynamic centre (Mach)": "centro aerodinámico (Mach)", "Hidden unless owned or Marketplace is available: ": "Oculto salvo si se posee o hay Marketplace: ", "New mission files: ": "Nuevos archivos de misión: ", "Camouflage type set to ": "Tipo de camuflaje fijado en ", "New title: ": "Nuevo título: ", "New profile background: ": "Nuevo fondo de perfil: ", "max speed with the launcher unfolded ": "velocidad máx. con el lanzador desplegado ", " spall liners added": "revestimientos antiesquirlas añadidos", "Radar designation source type set on ": "Tipo de fuente de designación radar fijado en ", "New popup: ": "Nuevo popup: ", "New banner: ": "Nuevo banner: ", "mission reworked (": "misión reelaborada (", " changes)": "cambios)", "player slots raised to ": "Plazas de jugadores aumentadas a ", " per team": " por equipo", "Nuclear Escalation: nuclear alarm sound added": "Alarma nuclear añadida (Nuclear Escalation)", "BR no longer hidden: ": "BR ya no oculto: ", "Night vision enabled in FPV mode: ": "Visión nocturna activada en modo FPV: ", "FPV missile thermal camera added to ": "Cámara térmica FPV añadida a ", " aircraft: ": " aviones: ", "Drop speed of mines / torpedoes ": "Velocidad de lanzamiento de minas / torpedos ", " variants)": " variantes)", "IR brightness multipliers ": "Multiplicadores de brillo IR ", " helicopters / aircraft": " helicópteros / aviones", "New camouflages for ": "Nuevos camuflajes para ", " vehicle: ": " vehículo: ", " vehicles: ": " vehículos: "},
    "de": {"Max speed changed (gear ratios): ": "Höchstgeschwindigkeit geändert (Getriebeübersetzung): ", " — forward ≈ ": " — vorwärts ≈ ", ", reverse ≈ ": ", rückwärts ≈ ", "GNSS launching disabled: ": "GNSS-Start deaktiviert: ", "GNSS launching enabled: ": "GNSS-Start aktiviert: ", "Visual detection changed: ": "Sichterkennung geändert: ", "base range for a 0 m target ": "Basisreichweite für ein 0-m-Ziel ", "range per metre of target size ": "Reichweite pro Meter Zielgröße ", "below-horizon multiplier ": "Multiplikator unter dem Horizont ", "Chaff added to the countermeasure launchers of ": "Düppel (Chaff) hinzugefügt zu den Täuschkörperwerfern von ", "Chaff removed from the countermeasure launchers of ": "Düppel (Chaff) entfernt von den Täuschkörperwerfern von ", "New decal: ": "Neues Decal: ", "Mission objects probably moved on: ": "Missionsobjekte vermutlich verschoben auf: ", ": time to lose instant detection removed (was ": ": Zeit bis zum Verlust der Sofortaufklärung entfernt (war ", ": airfield sounds disabled (×": ": Flugplatzgeräusche deaktiviert (×", "aerodynamic centre (Mach)": "aerodynamisches Zentrum (Mach)", "Hidden unless owned or Marketplace is available: ": "Versteckt, außer im Besitz oder mit Marketplace: ", "New mission files: ": "Neue Missionsdateien: ", "Camouflage type set to ": "Tarnungstyp gesetzt auf ", "New title: ": "Neuer Titel: ", "New profile background: ": "Neuer Profilhintergrund: ", "max speed with the launcher unfolded ": "Höchstgeschwindigkeit mit ausgeklapptem Werfer ", " spall liners added": "Splitterschutz hinzugefügt", "Radar designation source type set on ": "Radar-Zielzuweisungsquelle gesetzt bei ", "New popup: ": "Neues Popup: ", "New banner: ": "Neues Banner: ", "mission reworked (": "Mission überarbeitet (", " changes)": "Änderungen)", "player slots raised to ": "Spielerplätze erhöht auf ", " per team": " pro Team", "Nuclear Escalation: nuclear alarm sound added": "Atomalarm hinzugefügt (Nuclear Escalation)", "BR no longer hidden: ": "BR nicht mehr versteckt: ", "Night vision enabled in FPV mode: ": "Nachtsicht im FPV-Modus aktiviert: ", "FPV missile thermal camera added to ": "FPV-Wärmebildkamera hinzugefügt für ", " aircraft: ": " Flugzeuge: ", "Drop speed of mines / torpedoes ": "Abwurfgeschwindigkeit von Minen / Torpedos ", " variants)": " Varianten)", "IR brightness multipliers ": "IR-Helligkeitsmultiplikatoren ", " helicopters / aircraft": " Hubschrauber / Flugzeuge", "New camouflages for ": "Neue Tarnungen für ", " vehicle: ": " Fahrzeug: ", " vehicles: ": " Fahrzeuge: "},
    "ru": {"Max speed changed (gear ratios): ": "Макс. скорость изменена (передаточные числа): ", " — forward ≈ ": " — вперёд ≈ ", ", reverse ≈ ": ", назад ≈ ", "GNSS launching disabled: ": "Пуск по GNSS отключён: ", "GNSS launching enabled: ": "Пуск по GNSS включён: ", "Visual detection changed: ": "Визуальное обнаружение изменено: ", "base range for a 0 m target ": "базовая дальность для цели 0 м ", "range per metre of target size ": "дальность на метр размера цели ", "below-horizon multiplier ": "множитель ниже горизонта ", "Chaff added to the countermeasure launchers of ": "Дипольные отражатели (chaff) добавлены в пусковые установки помех: ", "Chaff removed from the countermeasure launchers of ": "Дипольные отражатели (chaff) убраны из пусковых установок помех: ", "New decal: ": "Новая декаль: ", "Mission objects probably moved on: ": "Объекты миссии, вероятно, перемещены на: ", ": time to lose instant detection removed (was ": ": время потери мгновенного обнаружения убрано (было ", ": airfield sounds disabled (×": ": звуки аэродрома отключены (×", "aerodynamic centre (Mach)": "аэродинамический центр (Мах)", "Hidden unless owned or Marketplace is available: ": "Скрыто, если нет в наличии или Marketplace: ", "New mission files: ": "Новые файлы миссий: ", "Camouflage type set to ": "Тип камуфляжа задан: ", "New title: ": "Новое звание: ", "New profile background: ": "Новый фон профиля: ", "max speed with the launcher unfolded ": "макс. скорость с развёрнутой пусковой ", " spall liners added": "противоосколочные подкладки добавлены", "Radar designation source type set on ": "Источник целеуказания РЛС задан у ", "New popup: ": "Новое окно: ", "New banner: ": "Новый баннер: ", "mission reworked (": "миссия переработана (", " changes)": "изменений)", "player slots raised to ": "Слотов игроков увеличено до ", " per team": " на команду", "Nuclear Escalation: nuclear alarm sound added": "Добавлен ядерный сигнал тревоги (Nuclear Escalation)", "BR no longer hidden: ": "БР больше не скрыт: ", "Night vision enabled in FPV mode: ": "Ночное видение в режиме FPV включено: ", "FPV missile thermal camera added to ": "Тепловизор FPV добавлен для ", " aircraft: ": " самолётов: ", "Drop speed of mines / torpedoes ": "Скорость сброса мин / торпед ", " variants)": " вариантов)", "IR brightness multipliers ": "Множители ИК-яркости ", " helicopters / aircraft": " вертолётов / самолётов", "New camouflages for ": "Новые камуфляжи для ", " vehicle: ": " машины: ", " vehicles: ": " машин: "},
}
for _l, _d in _MORE3_HL.items():
    HL_TEXT[_l].update(_d)


def localize_highlight(line: str, lang: str | None = None) -> str:
    """The fixed English phrases of a highlight in the person's language (names and numbers are untouched)."""
    table = HL_TEXT.get(lang or UI_LANG)
    if not table:
        return line
    for en in sorted(table, key=len, reverse=True):
        if en in line:
            line = line.replace(en, table[en])
    return line


DISCORD_AS_IMAGE = False          # GUI option: send the highlights as PNG picture(s) instead of embeds
DISCORD_ATTACH_IMAGES = True      # GUI option: attach the changed game images to the Discord messages
DISCORD_RENDERER = None           # set by the GUI: callable(list of highlight lines) -> list of PNG bytes
DISCORD_HIGHLIGHTS_ONLY = os.getenv("DATAMINE_DISCORD_HIGHLIGHTS_ONLY", "").strip().lower() in ("1", "true", "yes", "on")

STATE_FILE = Path(os.getenv("DATAMINE_STATE_FILE", STATE_DIR / "last_sha.json"))
POLL_INTERVAL = int(os.getenv("DATAMINE_POLL_INTERVAL", "900"))  # 15 min in --loop mode
HTTP_TIMEOUT = 30
BOX_MAX_WIDTH = 100
PICS_DIR = Path(os.getenv("DATAMINE_PICS_DIR", DATA_DIR / "pics"))

DUMP_DIR = Path(os.getenv("DATAMINE_DUMP_DIR", DATA_DIR / "dumps"))
DUMP_PATCH_MAX = 150_000      # chars kept per file patch in a dump (a lang csv line = ~1.5 KB)
DUMP_TOTAL_MAX = 3_000_000    # chars of patches kept per dump (a big update commit is huge)

FETCH_DEPTH = 100    # catch-up window (GitHub max per_page; same API cost as 30)
LEDGER_MAX = 200     # how many past alerted commits to remember (anti-duplicate)

# Discord attachment limits: 10 files / ~8 MB per message on a free server.
MAX_DISCORD_IMAGES = 3
MAX_DISCORD_BYTES = 8 * 1024 * 1024

# Images matching these folders get priority when picking what to attach.
PRIORITY_IMAGE_RE = re.compile(r"(loading|preview|hangar|changelog|release|shop|market)", re.IGNORECASE)
IMAGE_EXT_RE = re.compile(r"\.(jpg|jpeg|png|webp|gif)$", re.IGNORECASE)  # gif too: Discord animates it

HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "wt-datamine-watch",
    **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.getenv("GITHUB_TOKEN") else {}),
}

# Game-file paths worth watching (regex on file path).
# NOTE 2026-11: Gaijin/gszabi99 migrated many files to the compressed .blkx
# format and new locations (gamedata/flightmodels, gamedata/groundmodels).
# Patterns accept BOTH .blk and .blkx and both old and new paths.
INTERESTING_PATTERNS = {
    "NEW VEHICLE (flight model)": r"^aces\.vromfs\.bin_u/"
                                  r"(?:units/[^/]+/(flightmodel|.*\.blkx?)"
                                  r"|gamedata/flightmodels/[^/]+\.blkx?)$",
    "NEW VEHICLE (tank model)":   r"^aces\.vromfs\.bin_u/"
                                  r"(?:tankmodels/[^/]+/"
                                  r"|gamedata/groundmodels/[^/]+\.blkx?)",
    "NEW WEAPON":                 r"^aces\.vromfs\.bin_u/gamedata/weapons/"
                                  r"(rocketguns|groundmodels_scenery|weaponpresets|machineguns|cannons)/",
    "EVENT VEHICLE":              r"_event\.blkx?$",
    "SHOP ENTRY (wpcost)":        r"^char\.vromfs\.bin_u/config/wpcost\.blkx?$",
    "SHOP / EVENTS (shop blk)":   r"^char\.vromfs\.bin_u/config/shop(\.blkx?|/)",
    # lang files live in lang/<name>.csv (no numeric sub-folder); regional-lang holds the regional texts
    "LOCALIZATION HINT":          r"^(?:regional-)?lang\.vromfs\.bin_u/lang/(?:\d+/)?[^/]+\.(csv|blkx?)$",
    "GAME SETTINGS":              r"^char\.vromfs\.bin_u/config/game_settings\.blkx$",
    "REGIONAL (decals/skins/events)": r"^regional\.vromfs\.bin_u/.*\.blkx?$",
    "MARKETPLACE ITEM":          r"^(char|gui)\.vromfs\.bin_u/.*(market|inventory|dlc_entitlement)",
    "NEW IMAGE":                  r"\.(jpg|jpeg|png|webp|dds)$",
}

# Files whose unified diff (patch) is fetched and parsed for shop details.
SHOP_PATCH_PATH_RE = re.compile(r"^char\.vromfs\.bin_u/config/(wpcost\.blkx?|shop\.blkx?|shop/)")

# Files whose diff feeds the detailed analysis (stats, params, UI code, texts).
DETAIL_PATH_RE = re.compile(
    r"^(mis\.vromfs\.bin_u/.*\.blkx|char\.vromfs\.bin_u/config/unittags\.blkx|aces\.vromfs\.bin_u/(gamedata/(flightmodels|groundmodels|weapons|units|sensors|weaponpresets|damage_model|templates|levels|scenes|environments)/|wtlibs/|config/|tankmodels/|templates/)"
    r"|gui\.vromfs\.bin_u/.*\.(?:nut|das)$"
    r"|game\.vromfs\.bin_u/.*\.(?:das|nut)$"
    r"|(?:regional-)?lang\.vromfs\.bin_u/lang/[^/]+\.csv$"
    r"|regional\.vromfs\.bin_u/.*\.blkx?$"
    r"|char\.vromfs\.bin_u/config/(?:game_settings|unlocks)\.blkx$"
    r"|version$)")

# Readable names for the technical keys most often touched by balance changes.
KEY_LABELS = {
    "AfterburnerBoost": "WEP boost",
    "ThrottleBoost": "military power boost",
    "AfterburnerManifoldPressure": "WEP manifold pressure (ata)",
    "ManifoldPressure": "manifold pressure (ata)",
    "GovernorFast": "fast propeller governor",
    "GovernorSpeed": "propeller governor speed",
    "ClAfterCritLow": "propeller blade Cl after low critical angle",
    "ClAfterCritHigh": "propeller blade Cl after high critical angle",
    "fovVertAnglesOffsetPart": "vertical FoV angle offset (hydrophone camera)",
    "deadZoneDepth": "sonar dead zone depth (m)",
    "armorThickness": "armour thickness (mm)",
    "submerging": "submerging cooldown (s)",
    "hydroShockArmorQuality": "armour modifier against hydroshock damage",
    "genericDamageMult": "damage modifier against kinetic damage",
    "forceMemQuotaKB": "forced memory quota (KB, PS5 Pro preset)",
    "Mass": "mass (kg)", "Thrust": "thrust", "RPMMax": "max RPM",
    "Ceiling1": "engine ceiling (m)", "PowerAtCeiling1": "power at ceiling",
    "Power": "power", "MaxSpeed": "max speed", "CritAirSpeed": "critical speed",
    "CritAirSpeedMach": "critical Mach", "Length": "length", "Span": "wingspan",
    "Cd0": "zero-lift drag", "CdMin": "min drag", "Wing_Cl": "wing Cl",
    "FuelMass": "fuel mass", "EmptyMass": "empty mass",
    "targetClosureRateMin": "minimum target closure rate",
    "aimMaxDist": "max AI aim range", "attackMaxDist": "max AI attack range",
    "AttackMaxRadius": "max attack range", "threatSearchRad": "threat search radius",
    "EngineName": "engine sound", "EngineNameModification": "engine sound (upgraded)",
    "TrackSoundName": "track sounds", "TrackSoundNameCockpit": "track sounds (cockpit)",
    "TrackSoundNameAi": "track sounds (AI)",
    "minShipBowLifetime": "water foam min bow time",
    "maxShipBowLifetime": "water foam max bow time",
    "minShipTrailLifetime": "ship trail min lifetime",
    "maxShipTrailLifetime": "ship trail max lifetime",
}
PCT_KEYS = {"hydroShockArmorQuality", "genericDamageMult"}      # stored as a ratio, shown as a % in game
KM_KEYS = {"aimMaxDist", "attackMaxDist", "AttackMaxRadius", "threatSearchRad", "aimMinDist"}
DETAIL_MAX_PER_SUBJECT = 14
MAX_REPORT_SECTIONS = int(os.environ.get("DATAMINE_MAX_SECTIONS", "300"))   # a major update has ~2000
NOISE_KEYS = {"version"}

# Attributes extracted per shop entry (top-level-ish keys of a vehicle block).
SHOP_DETAIL_ATTRS = (
    "country", "rank", "event", "eventLabelId", "gift",
    "cost", "costGold", "showOnlyWhenBought", "reqRank", "nations",
)
SHOP_DISPLAY_MAX = 12   # entries shown per file (terminal + Discord)

# Economic rank -> Battle Rating:  BR = economicRank / 3 + 1.0
# (26 -> 9.7, 27 -> 10.0). Any key starting with "economicRank" is tracked.
BR_ATTR_RE = re.compile(r"^economicRank\w*$")
BR_MODE_LABELS = (("Arcade", "AB"), ("Historical", "RB"), ("Simulation", "SB"))

# Fallback when GitHub omits the patch of a big commit: wpcost is downloaded at
# the commit and at its parent, then compared entry by entry.
WPCOST_PATH_RE = re.compile(r"^char\.vromfs\.bin_u/config/wpcost\.blkx?$")
RAW_TIMEOUT = 90   # wpcost is several MB

# Vehicle folder names matching these get flagged as BIG.
BIG_DEAL_RE = re.compile(
    r"(submarine|stealth|^f[_-]?\d{2}|^su[_-]?\d{2,3}|^j[_-]?\d{1,2}|^mig[_-]?\d|"
    r"^yak[_-]?\d|^la[_-]?\d|^p[_-]?\d{1,2}|^b[_-]?\d{2}|^tu[_-]?\d|"
    r"rafale|typhoon|gripen|raptor|burgoyne|centurion|leopard)",
    re.IGNORECASE,
)

STATUS_MARK = {"added": "+", "modified": "~", "renamed": ">"}


# --------------------------------------------------------------------------- #
# ANSI helpers (terminal)                                                     #
# --------------------------------------------------------------------------- #

IS_TTY = sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if IS_TTY else text


BOLD    = lambda s: _c("1", s)
DIM     = lambda s: _c("2", s)
RED     = lambda s: _c("31", s)
YELLOW  = lambda s: _c("33", s)
GREEN   = lambda s: _c("32", s)
CYAN    = lambda s: _c("36", s)
MAGENTA = lambda s: _c("35", s)
PURPLE  = lambda s: _c("38;5;99", s)   # closest ANSI 256 to Proton purple


def github_link(text: str, url: str) -> str:
    """OSC 8 clickable hyperlink (works in Kitty, GNOME Terminal, most modern terminals)."""
    if not IS_TTY:
        return text
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\"


# --------------------------------------------------------------------------- #
# GitHub API helpers                                                          #
# --------------------------------------------------------------------------- #

NET_RETRIES = 3                      # extra attempts after a transient failure
NET_BACKOFF = 1.5                    # seconds, doubled after each attempt
LAST_NET_ERROR = None                # (translation key, kwargs) of the last network problem, None when fine


def set_net_error(key: str | None, **kw) -> None:
    """Remember the last network problem for the GUI (keys: net_offline, net_timeout, net_rate_limit,
    net_auth, net_webhook); set_net_error(None) clears it."""
    global LAST_NET_ERROR
    LAST_NET_ERROR = (key, kw) if key else None


def http_get(url: str, **kw):
    """requests.get with retries: connection errors, timeouts, HTTP 429 and 5xx are retried with a growing
    delay (Retry-After is honoured). Returns the last response, or raises the last connection error."""
    delay, last_exc, resp = NET_BACKOFF, None, None
    for attempt in range(NET_RETRIES + 1):
        try:
            resp, last_exc = requests.get(url, **kw), None
            if resp.status_code != 429 and resp.status_code < 500:
                return resp
            try:
                delay = min(float(resp.headers.get("Retry-After", delay)), 30)
            except (TypeError, ValueError):
                pass
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_exc = exc
        if attempt < NET_RETRIES:
            time.sleep(delay)
            delay *= 2
    if last_exc is not None:
        raise last_exc
    return resp


RELEASES_URL = "https://api.github.com/repos/pixtolero/wt-datamines-auto-analyzer/releases/latest"


def _ver_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])


def latest_release(current: str = ""):
    """(tag, url) of the newest GitHub release when it is newer than `current`, else None (also on any
    network failure: an update check must never get in the way)."""
    try:
        r = http_get(RELEASES_URL, headers=HEADERS, timeout=HTTP_TIMEOUT)
        if r.status_code != 200:
            return None
        j = r.json()
        tag = j.get("tag_name") or ""
        if tag and _ver_tuple(tag) > _ver_tuple(current):
            return tag, j.get("html_url") or ""
    except Exception:
        pass
    return None


def apply_token(token: str) -> None:
    """Use a GitHub token typed in the GUI: same effect as exporting GITHUB_TOKEN. An empty value removes it."""
    token = (token or "").strip()
    if token:
        os.environ["GITHUB_TOKEN"] = token
        HEADERS["Authorization"] = f"Bearer {token}"
    else:
        os.environ.pop("GITHUB_TOKEN", None)
        HEADERS.pop("Authorization", None)


# Notification categories: which kinds of highlights the person wants to hear about
NOTIFY_CATEGORIES = {
    "vehicles": ("🆕", "🚂", "🛒", "🎉", "🪖", "🛰"),
    "br": ("📈", "📉", "🌳"),
    "images": ("🖼", "🎨"),
    "economy": ("💰",),
    "weapons": ("🚀", "🧰", "🔫", "🔧", "🛩", "🛠", "✈", "🛡", "🚢", "📡"),
    "sounds": ("🔊",),
    "texts": ("📝", "🎯", "🏆", "🏷", "🏅", "🎁"),
}


def highlight_category(line: str) -> str:
    for cat, icons in NOTIFY_CATEGORIES.items():
        if line.startswith(icons):
            return cat
    return "other"


def matches_categories(res_details: dict, enabled) -> bool:
    """True when `enabled` is None (no filter) or one of the highlights is in an enabled category."""
    if enabled is None:
        return True
    hl = (res_details or {}).get("__highlights__") or []
    if not hl:
        return "other" in enabled or bool((res_details or {}).get("__new__") and "vehicles" in enabled)
    return any(highlight_category(l) in enabled for l in hl)


def history_save(path, cache: dict, keep: int = 60) -> None:
    """Persist the analysed commits (newest `keep`) so an old commit can be reopened without downloading.
    The raw diffs are dropped (they would weigh tens of MB); the highlights and details are kept."""
    import json as _json
    items = sorted(cache.values(), key=lambda r: r["commit"].get("date", ""), reverse=True)[:keep]
    slim = {r["commit"]["sha"]: {**r, "files": [{k: v for k, v in f.items() if k != "patch"} for f in r.get("files") or []]}
            for r in items}
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(_json.dumps(slim, default=list), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        pass


def history_load(path) -> dict:
    import json as _json
    try:
        data = _json.loads(Path(path).read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, dict) and "commit" in v and "details" in v}
    except (OSError, ValueError, AttributeError):
        return {}


def search_history(cache: dict, query: str, exclude=None, limit: int = 30) -> list:
    """Analysed commits (the cache kept between sessions) whose highlights, notes or changed-file paths
    contain `query` (case-insensitive). Newest first; each hit has a few matching snippets."""
    q = (query or "").strip().casefold()
    if not q:
        return []

    def texts(d):
        for subj, notes in (d or {}).items():
            if subj == "__images__":
                continue
            if isinstance(notes, (list, tuple, set)):
                for n in notes:
                    yield str(n)
            elif notes:
                yield str(notes)
            if not subj.startswith("__"):
                yield subj

    out = []
    for res in cache.values():
        c = res.get("commit") or {}
        if c.get("sha") == exclude:
            continue
        snips = []
        for t in texts(res.get("details")):
            if q in t.casefold() and t not in snips:
                snips.append(t)
        for f in res.get("files") or []:
            if q in (f.get("path") or f.get("filename") or "").casefold():
                snips.append((f.get("path") or f.get("filename")).rsplit("/", 1)[-1])
                break
        if snips:
            out.append({"sha": c.get("sha"), "title": c.get("message") or str(c.get("sha"))[:7],
                        "date": c.get("date", ""), "snippets": snips[:3]})
    out.sort(key=lambda h: h["date"], reverse=True)
    return out[:limit]


def github_get(url: str):
    """Returns parsed JSON, or None on ANY failure (incl. rate limit). Transient failures are retried; the
    reason of a final failure is kept in LAST_NET_ERROR."""
    try:
        resp = http_get(url, headers=HEADERS, timeout=HTTP_TIMEOUT)
        if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
            reset = int(resp.headers.get("X-RateLimit-Reset", "0"))
            wait = max(reset - int(time.time()), 60)
            set_net_error("net_rate_limit", minutes=wait // 60 + 1)
            print(RED(f"  GitHub rate limit hit, resets in {wait}s (export GITHUB_TOKEN to raise limits)."))
            return None
        if resp.status_code == 401:
            set_net_error("net_auth")
            print(RED("  GitHub refused the token (401): check GITHUB_TOKEN."))
            return None
        resp.raise_for_status()
        set_net_error(None)
        return resp.json()
    except requests.Timeout as exc:
        set_net_error("net_timeout")
        print(RED(f"  GitHub request timed out ({url}): {exc}"))
        return None
    except requests.ConnectionError as exc:
        set_net_error("net_offline")
        print(RED(f"  No connection to GitHub ({url}): {exc}"))
        return None
    except requests.RequestException as exc:
        print(RED(f"  GitHub request failed ({url}): {exc}"))
        return None


def fetch_recent_commits(per_page: int = FETCH_DEPTH) -> list | None:
    """None signals a hard failure — caller must not update state.
    Returns commits NEWEST-FIRST (GitHub order)."""
    data = github_get(f"{API_BASE}/commits?per_page={per_page}")
    if not isinstance(data, list):
        return None
    return [
        {
            "sha": c["sha"],
            "message": (c["commit"]["message"] or "").splitlines()[0][:200],
            "author": (c["commit"]["author"]["name"] if c["commit"].get("author") else "unknown"),
            "date": c["commit"]["author"]["date"] if c["commit"].get("author") else "",
            "url": c["html_url"],
        }
        for c in data
    ]


_PROGRESS = threading.local()


def set_progress(cb) -> None:
    """Register, for the CURRENT thread, a callback cb(fraction 0..1, text) fed during a long analysis."""
    _PROGRESS.cb = cb


def progress(frac: float, key: str = "", **kw) -> None:
    """Report progress: `key` is a translation key of the GUI (p_fetch, p_files, p_diffs…), kw its arguments."""
    cb = getattr(_PROGRESS, "cb", None)
    if cb:
        try:
            cb(max(0.0, min(1.0, frac)), key, kw)
        except (TypeError, ValueError, AttributeError):
            pass


def fetch_commit_details(sha: str) -> tuple[list | None, bool, str | None]:
    """Return ([{path, status, patch?}] or None on failure, truncated, parent_sha).
    The unified diff ("patch") is kept ONLY for shop files (wpcost/shop) —
    it is what powers the detailed SHOP ENTRY / BR parsing. parent_sha feeds
    the raw-file fallback used when GitHub omits that patch."""
    data = fetch_commit_full(sha)
    return commit_files(data)


FILES_PER_PAGE = 300     # GitHub max for the files list of ONE commit response
FILES_MAX_PAGES = 10     # GitHub hard limit: 3000 files per commit


LARGE_COMMITS: dict = {}        # sha -> lines to show: GitHub gave no (or a capped) file list for this commit

GIT_CACHE_DIR = Path(os.environ.get("DATAMINE_GIT_DIR", str(CACHE_DIR / "repo")))
GIT_MAX_PATCHES = int(os.environ.get("DATAMINE_GIT_MAX_PATCHES", "2500"))
GIT_MAX_PATCH_CHARS = 2_000_000     # a single diff bigger than this is treated like GitHub does: no patch
GIT_DISABLED = os.environ.get("DATAMINE_NO_GIT", "") not in ("", "0")


def _git(*args, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(GIT_CACHE_DIR), *args], capture_output=True, text=True,
                          errors="replace", timeout=timeout)


def _git_priority(path: str) -> int:
    """Which diffs to read first when a commit has more candidates than GIT_MAX_PATCHES."""
    if path == "version" or path.startswith(("char.", "lang.", "lang_extra.", "regional", "game.")):
        return 0
    if re.match(r"^aces\.vromfs\.bin_u/(?:gamedata/(?:flightmodels|groundmodels|units|weapons|sensors)|config|tankmodels)/", path):
        return 1
    if path.startswith("gui."):
        return 2
    return 3


def git_commit_files(sha: str, parent_sha: str) -> list | None:
    """Full file list (+ patches of the interesting files) of a commit GitHub's API cannot describe,
    using a blob-less partial clone kept in GIT_CACHE_DIR: only trees are downloaded, a file's
    content is fetched on demand when it is diffed. Returns API-shaped entries, None on any failure."""
    if GIT_DISABLED:
        return None
    try:
        if not (GIT_CACHE_DIR / ".git").exists():
            GIT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for cmd in (["init", "-q"], ["remote", "add", "origin", f"https://github.com/{REPO}.git"],
                        ["config", "extensions.partialClone", "origin"], ["config", "gc.auto", "0"]):
                _git(*cmd)
        for ref in (sha,):
            r = _git("fetch", "-q", "--filter=blob:none", "--depth=2", "origin", ref, timeout=900)
            if r.returncode != 0:
                print(DIM(f"    git fetch failed: {r.stderr.strip()[:200]}"))
                return None
        if _git("cat-file", "-e", parent_sha).returncode != 0:
            r = _git("fetch", "-q", "--filter=blob:none", "--depth=1", "origin", parent_sha, timeout=900)
            if r.returncode != 0:
                return None
        names = _git("diff", "--name-status", "--no-renames", parent_sha, sha, timeout=300)
        if names.returncode != 0:
            return None
        status_of = {"A": "added", "D": "removed", "M": "modified"}
        entries: dict = {}
        for line in names.stdout.splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2 and parts[0][:1] in status_of:
                entries[parts[1]] = {"filename": parts[1], "status": status_of[parts[0][:1]],
                                     "additions": 0, "deletions": 0, "changes": 0}
        want = sorted((p for p in entries if (DETAIL_PATH_RE.search(p) or SHOP_PATCH_PATH_RE.search(p))),
                      key=lambda p: (_git_priority(p), p))[:GIT_MAX_PATCHES]
        for i in range(0, len(want), 150):
            chunk = want[i:i + 150]
            r = _git("diff", "-U3", "--no-renames", parent_sha, sha, "--", *chunk, timeout=900)
            if r.returncode != 0:
                continue
            for piece in re.split(r"(?m)^diff --git ", r.stdout)[1:]:
                head, _, body = piece.partition("\n")
                path = head.rsplit(" b/", 1)[-1] if " b/" in head else None
                if path not in entries or "@@" not in body:
                    continue
                patch = body[body.index("@@"):]
                if len(patch) > GIT_MAX_PATCH_CHARS:
                    continue
                e = entries[path]
                e["patch"] = patch.rstrip("\n")
                e["additions"] = sum(1 for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++"))
                e["deletions"] = sum(1 for l in patch.splitlines() if l.startswith("-") and not l.startswith("---"))
                e["changes"] = e["additions"] + e["deletions"]
        return list(entries.values())
    except (OSError, subprocess.SubprocessError) as exc:
        print(DIM(f"    git unavailable: {exc}"))
        return None


def _large_note_git(files: list) -> list:
    st = {k: sum(1 for f in files if f["status"] == k) for k in ("added", "removed", "modified")}
    with_patch = sum(1 for f in files if f.get("patch"))
    return [f"GitHub's API gave no complete file list for this commit; it was analysed locally with git: "
            f"{len(files)} files changed ({st['added']} added, {st['removed']} removed, {st['modified']} modified)",
            f"diffs read for {with_patch} files (most relevant first, cap DATAMINE_GIT_MAX_PATCHES={GIT_MAX_PATCHES}); "
            "the rest are only counted"]


LARGE_WARNING_RAW = [
    "GitHub's API gave no complete file list for this commit (the diff is too large), so this "
    "analysis only covers a few key files (version, game settings, texts)",
    "vehicles, weapons, shop and BR changes are NOT analysed: read the changelog gist or the commit page "
    "(install git to analyse such commits fully)"]

# Small / medium files that are diffed locally (raw download of both revisions) when GitHub's API
# returns no file list for a huge commit.
LARGE_FALLBACK_FILES = (
    "version",
    "char.vromfs.bin_u/config/game_settings.blkx",
    "lang.vromfs.bin_u/lang/ui.csv", "lang.vromfs.bin_u/lang/menu.csv",
    "lang.vromfs.bin_u/lang/inf.csv", "lang.vromfs.bin_u/lang/units.csv",
    "lang.vromfs.bin_u/lang/missions_objectives.csv", "lang.vromfs.bin_u/lang/missions_versus.csv",
    "lang.vromfs.bin_u/lang/unlocks_achievements.csv",
    "regional-lang.vromfs.bin_u/lang/special_events.csv",
    "regional-lang.vromfs.bin_u/lang/regional_trophies.csv",
)


def _local_unified_diff(old: list, new: list) -> str:
    """`diff -U3` on two line lists, without the ---/+++ header (same shape as a GitHub patch)."""
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp, "a"), Path(tmp, "b")
        a.write_text("\n".join(old) + "\n", encoding="utf-8")   # trailing newline: no bogus last-line diff
        b.write_text("\n".join(new) + "\n", encoding="utf-8")
        try:
            res = subprocess.run(["diff", "-U3", str(a), str(b)], capture_output=True, text=True, timeout=90)
            text = res.stdout
        except (OSError, subprocess.SubprocessError):
            import difflib
            text = "\n".join(difflib.unified_diff(old, new, n=3, lineterm=""))
    return "\n".join(text.splitlines()[2:]) if text.startswith("---") else text


def fallback_files(sha: str, parent_sha: str) -> list:
    """GitHub-API-shaped file entries for LARGE_FALLBACK_FILES that differ between parent and sha."""
    out = []
    for path in LARGE_FALLBACK_FILES:
        new, old = raw_lines(sha, path), raw_lines(parent_sha, path)
        if new is None and old is None:
            continue
        if old is None:
            status, old = "added", []
        elif new is None:
            status, new = "removed", []
        elif old == new:
            continue
        else:
            status = "modified"
        patch = _local_unified_diff(old, new)
        if not patch:
            continue
        adds = sum(1 for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++"))
        dels = sum(1 for l in patch.splitlines() if l.startswith("-") and not l.startswith("---"))
        out.append({"filename": path, "status": status, "additions": adds, "deletions": dels,
                    "changes": adds + dels, "patch": patch})
    return out


LOCAL_DIFF_MAX_FILES = 320      # at most this many omitted diffs are rebuilt per commit (2 downloads each)
LOCAL_DIFF_WORKERS = 8          # ... downloaded in parallel
LOCAL_DIFF_MAX_LINES = 30000    # ... and only for files whose change is not absurdly big


# Files that decide what a commit is about (new vehicles, BR, events, packs, unlocks): their patch is
# rebuilt first and does not count against LOCAL_DIFF_MAX_FILES, whatever size GitHub reports.
KEY_PATCH_RE = re.compile(
    r"^(?:char\.vromfs\.bin_u/config/(?:shop|wpcost|unittags|unlocks|skins|game_settings|rank)\.blkx"
    r"|lang\.vromfs\.bin_u/lang/(?:units|unlocks_[\w]+)\.csv"
    r"|regional-lang\.vromfs\.bin_u/lang/(?:special_events|regional_trophies|regional_titles|regional_decals)\.csv"
    r"|regional\.vromfs\.bin_u/config/(?:unlocks_ext|decals_ext|gui_regional)\.blkx)$")


def fill_missing_patches(files: list, sha: str, parent_sha: str | None) -> int:
    """GitHub leaves out the patch of very large changes. Download both revisions of the files that
    matter and diff them here, so the usual analysis applies. Key files (shop, wpcost, unittags,
    vehicle / event texts) always come first and are never crowded out by the thousands of vehicle
    models of a major update; then the smallest vehicle diffs, up to LOCAL_DIFF_MAX_FILES.
    Returns how many patches were rebuilt."""
    if not parent_sha:
        return 0
    missing = [f for f in files if not f.get("patch") and f.get("status") == "modified" and f["path"] != "version"]
    key = [f for f in missing if KEY_PATCH_RE.match(f["path"])]
    cand = [f for f in missing if f not in key and DETAIL_PATH_RE.search(f["path"])
            and 0 < (f.get("changes") or 0) <= LOCAL_DIFF_MAX_LINES]
    cand.sort(key=lambda f: (not VEHICLE_FILE_RE.match(f["path"]), f.get("changes") or 0))
    done = 0
    todo = key + cand[:LOCAL_DIFF_MAX_FILES]
    if len(todo) > 1:                          # fetch every revision in parallel; the loop below then reads the cache
        from concurrent.futures import ThreadPoolExecutor
        fetched, t0 = 0, time.time()
        with ThreadPoolExecutor(max_workers=LOCAL_DIFF_WORKERS) as pool:
            jobs = [pool.submit(raw_lines, ref, f["path"]) for f in todo for ref in (sha, parent_sha)]
            for fut in jobs:
                try:
                    fut.result()
                except (requests.RequestException, OSError, ValueError):
                    pass
                fetched += 1
                if fetched % 10 == 0:
                    progress(0.2 + 0.55 * fetched / len(jobs), "p_diffs", n=fetched // 2, total=len(todo))
    if len(todo) > 1:
        print(DIM(f"  local diffs: {len(todo)} files, {2 * len(todo)} downloads in {time.time() - t0:.1f}s "
                  f"({LOCAL_DIFF_WORKERS} workers)"))
    for n, f in enumerate(todo, 1):
        if n % 20 == 1 or n == len(todo):
            progress(0.75 + 0.1 * n / len(todo), "p_diffs", n=n, total=len(todo))
        new, old = raw_lines(sha, f["path"]), raw_lines(parent_sha, f["path"])
        if new is None or old is None:
            continue
        patch = _local_unified_diff(old, new)
        if patch:
            f["patch"] = patch
            f["additions"] = sum(1 for l in patch.splitlines() if l.startswith("+"))
            f["deletions"] = sum(1 for l in patch.splitlines() if l.startswith("-"))
            f["changes"] = f["additions"] + f["deletions"]
            done += 1
    return done


def _paged_files(url_base: str) -> list:
    files, page = [], 0
    while page < FILES_MAX_PAGES:
        page += 1
        progress(0.02 + 0.08 * page / FILES_MAX_PAGES, "p_files", page=page)
        data = github_get(f"{url_base}per_page={FILES_PER_PAGE}&page={page}")
        got = (data or {}).get("files") if isinstance(data, dict) else None
        if not got:
            break
        files.extend(got)
        if len(got) < FILES_PER_PAGE:
            break
    return files


def fetch_commit_full(ref: str):
    """Commit JSON with the COMPLETE file list. GitHub returns at most 300 files per
    response (a big update commit has 1000+), the rest comes with ?page=2,3...
    Returns None if the first page fails; if a later page fails, what was
    gathered is kept (so a big update is still analysed, partially)."""
    data = github_get(f"{API_BASE}/commits/{ref}?per_page={FILES_PER_PAGE}&page=1")
    if not isinstance(data, dict):
        return None
    files = list(data.get("files", []))
    parents = data.get("parents") or []
    if not files and parents:
        # GitHub gives no file list (and stats 0) when the diff is too large for the API: try the
        # compare endpoint, then diff a few key files ourselves from the raw revisions.
        psha = parents[0].get("sha") if isinstance(parents[0], dict) else parents[0]
        print(YELLOW("  ⚠ GitHub returned no file list for this commit (diff too large?) — trying the compare endpoint."))
        full_sha = data.get("sha") or ref
        files = _paged_files(f"{API_BASE}/compare/{psha}...{full_sha}?")
        if not files:
            files = git_commit_files(full_sha, psha) or []
            if files:
                print(YELLOW(f"  ⚠ no file list from GitHub — analysed with git instead: {len(files)} files."))
                LARGE_COMMITS[full_sha] = _large_note_git(files)
            else:
                files = fallback_files(full_sha, psha)
                print(YELLOW(f"  ⚠ still nothing: analysing {len(files)} key file(s) from the raw revisions only."))
                LARGE_COMMITS[full_sha] = LARGE_WARNING_RAW
        data["files"] = files
        return data
    page = 1
    while len(data.get("files", [])) >= FILES_PER_PAGE and page < FILES_MAX_PAGES:
        page += 1
        nxt = github_get(f"{API_BASE}/commits/{ref}?per_page={FILES_PER_PAGE}&page={page}")
        if not isinstance(nxt, dict) or not nxt.get("files"):
            print(YELLOW(f"  ⚠ page {page} of the file list failed — continuing with {len(files)} files."))
            break
        files.extend(nxt["files"])
        if len(nxt["files"]) < FILES_PER_PAGE:
            break
    data["files"] = files
    if len(files) >= FILES_PER_PAGE * FILES_MAX_PAGES and parents:
        # GitHub stops at 3000 files per commit: get the whole list with git
        psha = parents[0].get("sha") if isinstance(parents[0], dict) else parents[0]
        more = git_commit_files(data.get("sha") or ref, psha)
        if more and len(more) > len(files):
            print(YELLOW(f"  ⚠ GitHub capped the list at {len(files)} files — {len(more)} files found with git."))
            data["files"] = more
            LARGE_COMMITS[data.get("sha") or ref] = _large_note_git(more)
            return data
    if page > 1:
        print(DIM(f"  file list: {len(files)} files over {page} page(s)."))
    return data


def commit_files(data) -> tuple[list | None, bool, str | None]:
    """Same result as fetch_commit_details, from an already downloaded commit JSON."""
    if not isinstance(data, dict):
        return None, False, None
    parents = data.get("parents") or []
    parent_sha = parents[0].get("sha") if parents else None
    files = data.get("files", [])
    truncated = len(files) >= FILES_PER_PAGE * FILES_MAX_PAGES  # GitHub caps a commit at 3000 files
    out = []
    for f in files:
        entry = {"path": f["filename"], "status": f["status"], "changes": f.get("changes", 0),
                 "additions": f.get("additions", 0), "deletions": f.get("deletions", 0)}
        if f.get("patch") and (SHOP_PATCH_PATH_RE.search(f["filename"])
                               or DETAIL_PATH_RE.search(f["filename"])):
            entry["patch"] = f["patch"]
        out.append(entry)
    return out, truncated, parent_sha


def fetch_raw_json(ref: str, path: str):
    """Download a repo file at a given commit/ref and parse it as JSON (None on failure)."""
    url = f"https://raw.githubusercontent.com/{REPO}/{ref}/{path}"
    try:
        resp = http_get(url, headers=HEADERS, timeout=RAW_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        print(DIM(f"    raw fetch failed: {path}@{ref[:8]} ({exc})"))
        return None


def download_images(commit_sha: str, paths: list) -> tuple[int, int]:
    """
    Download ALL changed images (added AND modified) into
    PICS_DIR/<short-sha>/<relative path>. Returns (ok, failed).
    Existing files count as ok.
    """
    if not paths:
        return 0, 0
    dest_root = PICS_DIR / commit_sha[:8]
    ok = failed = 0
    for path in paths:
        if not re.search(r"\.(jpg|jpeg|png|webp|gif|avif|dds)$", path, re.IGNORECASE):
            continue
        dest = dest_root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            ok += 1
            continue
        try:
            resp = http_get(f"{RAW_BASE}/{path}", headers=HEADERS, timeout=HTTP_TIMEOUT)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
            ok += 1
        except requests.RequestException as exc:
            print(DIM(f"    download failed: {path} ({exc})"))
            failed += 1
    return ok, failed


def collect_attachments(commit_sha: str) -> list[Path]:
    """
    Scan the commit's local image folder (wt_pics/<sha8>/) and pick up to
    MAX_DISCORD_IMAGES displayable images under MAX_DISCORD_BYTES —
    including files downloaded by previous runs.
    """
    dest_root = PICS_DIR / commit_sha[:8]
    if not dest_root.exists():
        return []

    candidates = [p for p in dest_root.rglob("*") if p.is_file() and IMAGE_EXT_RE.search(p.name)]
    # DDS textures don't render in Discord — excluded via IMAGE_EXT_RE above.

    def score(p: Path):
        rel = str(p.relative_to(dest_root))
        return (0 if PRIORITY_IMAGE_RE.search(rel) else 1, -p.stat().st_size)

    chosen, total = [], 0
    for p in sorted(candidates, key=score):
        if len(chosen) >= MAX_DISCORD_IMAGES:
            break
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if total + size > MAX_DISCORD_BYTES:
            continue
        chosen.append(p)
        total += size
    return chosen


# --------------------------------------------------------------------------- #
# Discord webhook                                                             #
# --------------------------------------------------------------------------- #

EMBED_COLORS = {
    "normal": 0x6D4AFF,   # Proton purple
    "big":    0xFF5555,   # red when a big deal vehicle is spotted
}


EMBED_TOTAL_MAX = 5800   # Discord hard limit is 6000 characters over title+description+fields+footer


def _embed_size(embed: dict) -> int:
    n = len(embed.get("title", "")) + len(embed.get("description", "")) \
        + len(embed.get("footer", {}).get("text", ""))
    return n + sum(len(f["name"]) + len(f["value"]) for f in embed.get("fields", []))


def highlight_attachments(sha: str, entries: list, limit: int = 9) -> list:
    """Local files of the highlight images ("label|path" entries) that Discord can display."""
    paths = [e.split("|", 1)[1] for e in entries if "|" in e]
    paths = [p for p in paths if IMAGE_EXT_RE.search(p)][:limit]
    download_images(sha, paths)
    return [f for f in (PICS_DIR / sha[:8] / p for p in paths) if f.is_file()]


def split_highlight(line: str):
    """"🆕 Name (country): tier 5, BR 9.0 — note" -> ("🆕", "Name (country)", ["tier 5", "BR 9.0", "note"])."""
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
        items = [x.strip() for x in tail.split("; ")] if "; " in tail else \
            [x.strip() for x in re.split(r",\s+(?![^()]*\))", tail)]
    if extra:
        items.append(extra.strip())
    return icon, head.strip(), [i for i in items if i]



# Highlights-only mode: the COMPLETE highlights are sent as text, one embed per category (coloured),
# packed into as many messages as Discord's limits require (10 embeds / 6000 characters per message).
HL_DISCORD_GROUPS = (       # (icons, title, colour)
    (("🆕",), "🆕 New vehicles", 0x57F287),
    (("📈",), "📈 BR changes", 0xF39C12),
    (("🛒",), "🛒 Pre-orders", 0xF1C40F),
    (("🚂", "🧩", "🛰️"), "🚂 Vehicle models", 0xE74C3C),
    (("🪖",), "🪖 Infantry", 0x95A5A6),
    (("🎉",), "🎉 Events", 0x3498DB),
    (("🎨", "🏷"), "🎨 Skins & art", 0x9B59B6),
    (("🔊",), "🔊 Sounds", 0xE67E22),
)
HL_EMBED_DESC_MAX = 3900


def highlight_text(line: str, icon_too: bool = False) -> str:
    """One highlight as markdown: "**Name [USA]** — tier IX · BR 15.0", long detail lists as bullets
    (the icon is already in the embed title, except for the "other" group)."""
    icon, head, items = split_highlight(line)
    lead = f"{icon} " if icon_too else ""
    if not items:
        return f"{lead}**{head}**"
    inline = " · ".join(items)
    if len(items) <= 4 and len(inline) <= 170:
        return f"{lead}**{head}** — {inline}"
    return f"{lead}**{head}**\n" + "\n".join(f"• {i}" for i in items)


def _chunk_lines(lines: list, limit: int) -> list:
    chunks, cur, size = [], [], 0
    for ln in lines:
        while len(ln) > limit:                                   # absurdly long single entry: hard split
            cut = ln.rfind("\n", 0, limit)
            cut = cut if cut > 0 else limit
            if cur:
                chunks.append("\n".join(cur))
                cur, size = [], 0
            chunks.append(ln[:cut])
            ln = ln[cut:].lstrip("\n")
        if cur and size + len(ln) + 1 > limit:
            chunks.append("\n".join(cur))
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def highlight_sections(hl: list) -> list:
    """Highlights grouped by category: [(title, colour, [markdown text, ...])]."""
    buckets = {title: [] for _, title, _ in HL_DISCORD_GROUPS}
    other = []
    for line in hl:
        icon = line.split(" ", 1)[0]
        for icons, title, _ in HL_DISCORD_GROUPS:
            if icon in icons:
                buckets[title].append(highlight_text(line))
                break
        else:
            other.append(highlight_text(line, icon_too=True))
    out = [(title, col, buckets[title]) for _, title, col in HL_DISCORD_GROUPS if buckets[title]]
    if other:
        out.append(("⭐ Other highlights", 0x7F8C8D, other))
    return out


def discord_pack(embeds: list, max_messages: int | None = None) -> tuple[list, int]:
    """Pack embeds into messages (<= 10 embeds and <= EMBED_TOTAL_MAX characters each). With max_messages,
    the trailing embeds that do not fit are dropped: returns (messages, number of dropped embeds)."""
    messages, cur, size = [], [], 0
    for e in embeds:
        n = _embed_size(e)
        if cur and (len(cur) >= 10 or size + n > EMBED_TOTAL_MAX):
            messages.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        messages.append(cur)
    dropped = 0
    if max_messages and len(messages) > max_messages:
        dropped = sum(len(m) for m in messages[max_messages:])
        messages = messages[:max_messages]
    return messages, dropped


def discord_messages(commit: dict, sections: list, title: str, description: str = "", n_images: int = 0,
                     color: int | None = None, max_messages: int | None = None,
                     more_hint: str = "") -> list:
    """sections = [(title, colour, [markdown text, ...])] -> messages (lists of embeds) within Discord's limits:
    a header embed, then one coloured embed per section (split when over 3900 characters)."""
    counts: dict = {}
    for t, _, ls in sections:                            # one counter per icon (many 🔬 sections -> one total)
        counts[t.split(" ", 1)[0]] = counts.get(t.split(" ", 1)[0], 0) + len(ls)
    summary = " · ".join(f"{icon} {n}" for icon, n in counts.items())
    desc = description or commit["message"][:300]
    head = {
        "title": title,
        "url": commit["url"],
        "description": (desc + (f"\n\n{summary}" if summary else ""))[:3900],
        "color": color if color is not None else EMBED_COLORS["normal"],
        "footer": {"text": f"{REPO} • by {commit['author']}"},
        "timestamp": commit["date"] or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if n_images:
        head["description"] += f"\n\n🖼 {n_images} image(s) in the last message."
    embeds = [head]
    for name, col, lines in sections:
        chunks = _chunk_lines(lines, HL_EMBED_DESC_MAX)
        for i, ch in enumerate(chunks):
            label = f"{name} ({len(lines)})" if i == 0 else f"{name} — {i + 1}/{len(chunks)}"
            embeds.append({"title": label[:256], "description": ch, "color": col})
    messages, dropped = discord_pack(embeds, max_messages)
    if dropped:
        note = {"description": f"… {dropped} more block(s) not shown. {more_hint}".strip()[:4000], "color": 0x7F8C8D}
        if len(messages[-1]) >= 10 or sum(_embed_size(e) for e in messages[-1]) + _embed_size(note) > EMBED_TOTAL_MAX:
            messages[-1].pop()
            note["description"] = f"… {dropped + 1} more block(s) not shown. {more_hint}".strip()[:4000]
        messages[-1].append(note)
    return messages


def discord_highlight_messages(commit: dict, hl: list, n_images: int = 0, color: int | None = None,
                               title: str | None = None) -> list:
    """The complete highlights as Discord messages (highlights-only mode)."""
    return discord_messages(commit, highlight_sections(hl), title or f"⭐ Datamine highlights {commit['sha'][:8]}",
                            n_images=n_images, color=color)


def _discord_files(paths: list) -> list:
    files = []
    for i, p in enumerate(paths):
        mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(p.suffix.lower(), "image/jpeg")
        files.append((f"files[{i}]", (p.name, p.read_bytes(), mime)))
    return files


DISCORD_ERRORS = {400: "rejected the message (too big or malformed)", 401: "refused the webhook token",
                  404: "webhook not found: it was deleted or the URL is wrong", 413: "refused the files (too big)"}


def _discord_post(payload: dict, paths: list | None = None) -> bool:
    def once():
        if paths:
            return requests.post(DISCORD_WEBHOOK_URL, data={"payload_json": json.dumps(payload)},
                                 files=_discord_files(paths), timeout=HTTP_TIMEOUT)
        return requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=HTTP_TIMEOUT)
    delay = NET_BACKOFF
    for attempt in range(NET_RETRIES + 1):
        try:
            resp = once()
        except (requests.ConnectionError, requests.Timeout) as exc:
            if attempt == NET_RETRIES:
                set_net_error("net_offline")
                print(RED(f"  Discord unreachable after {NET_RETRIES + 1} attempts: {exc}"))
                return False
            time.sleep(delay)
            delay *= 2
            continue
        if resp.status_code == 429 or resp.status_code >= 500:     # rate limited / Discord hiccup: wait, retry
            if attempt < NET_RETRIES:
                try:
                    wait = float(resp.json().get("retry_after", delay)) if resp.status_code == 429 else delay
                except ValueError:
                    wait = delay
                time.sleep(min(wait, 30))
                delay *= 2
                continue
        break
    if resp.status_code not in (200, 204):
        reason = DISCORD_ERRORS.get(resp.status_code, "failed")
        set_net_error("net_webhook", code=resp.status_code)
        print(RED(f"  Discord {reason} ({resp.status_code}): {resp.text[:200]}"))
        return False
    return True


def post_discord_messages(messages: list, attachments: list) -> bool:
    """Post the embed messages in order, then the images in a message of their own: Discord always draws
    attachments above the embeds of the same message, so this keeps the images after the text."""
    try:
        for i, embeds in enumerate(messages):
            if not _discord_post({"embeds": embeds}):
                return False
            if i < len(messages) - 1 or attachments:
                time.sleep(0.6)                                  # stay far from the webhook rate limit
        if attachments:
            return _discord_post({"content": "🖼 **Images**"}, attachments)
        return True
    except requests.RequestException as exc:
        print(RED(f"  Discord webhook unreachable: {exc}"))
        return False
    except OSError as exc:
        print(RED(f"  Could not read image for Discord: {exc}"))
        return False


SAMPLE_HIGHLIGHTS = [
    "🚂 Unusual vehicles (aero / rail-car type chassis): example_aero_chassis",
    "🆕 Example Fighter [USA]: tier VIII, BR 12.0, premium: 9980 GE, release 2026-12-15",
    "🆕 Example Tank [GER]: tier VI, BR 6.7",
    "🛒 Pre-order: Example Pack: Example Fighter [USA]",
    "📈 Example Fighter: Air AB 11.7 → 12.0; Air RB 11.7 → 12.0; Air SB 11.3 → 11.7",
    "🪖 New infantry: example_rifle [USA]: tier VI, BR 10.0",
    "🔊 Sound changes: example_engine_sound",
    "🎉 Example event: double rewards",
]


def _sample_png(w: int = 240, h: int = 120) -> bytes:
    """A small gradient PNG, built without any imaging library."""
    import struct
    import zlib
    rows = b"".join(b"\x00" + b"".join(bytes((40 + 200 * x // w, 90 + 100 * y // h, 220 - 150 * x // w))
                                       for x in range(w)) for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def send_discord_test() -> bool:
    """Post a sample message (every category + one image) to check the webhook and the layout."""
    if not DISCORD_WEBHOOK_URL:
        print(YELLOW("Discord: no webhook configured."))
        return False
    commit = {"sha": "0" * 40, "message": f"Test message from WT Datamine Watch {__version__}",
              "url": f"https://github.com/{REPO}", "author": "WT Datamine Watch",
              "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "sample.png"
        png.write_bytes(_sample_png())
        messages = discord_highlight_messages(commit, SAMPLE_HIGHLIGHTS, 1, title="🧪 Test message")
        ok = post_discord_messages(messages, [png])
    print(GREEN("Discord: test message sent.") if ok else RED("Discord: the test message failed."))
    return ok


VERSION_KEYS = ("dev", "wip", "reg")


def version_changes(old: dict, new: dict) -> list:
    """[(key, old, new)] for the game versions (dev / wip / reg) that changed. Nothing is reported for a
    version that was unknown before (first run) or that could not be downloaded this time."""
    return [(k, old[k], new[k]) for k in VERSION_KEYS if old.get(k) and new.get(k) and old[k] != new[k]]


def send_discord_versions(changes: list, labels: dict | None = None) -> bool:
    """A short embed announcing new game versions: changes = [(key, old, new)]."""
    if not DISCORD_WEBHOOK_URL or not changes:
        return False
    labels = labels or {"dev": "Dev", "wip": "WiP live", "reg": "Regular live"}
    embed = {"title": "🚀 New game version" + ("s" if len(changes) > 1 else ""), "color": 0x2ECC71,
             "description": "\n".join(f"**{labels.get(k, k)}**: `{o}` → `{n}`" for k, o, n in changes),
             "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return post_discord_messages([[embed]], [])


def send_discord_highlights(commit: dict, hl: list, attachments: list, color: int | None = None) -> bool:
    """Highlights-only mode: every highlight as text (several messages when needed), then the images."""
    return post_discord_messages(discord_highlight_messages(commit, hl, len(attachments), color), attachments)


def send_discord_pngs(commit: dict, pngs: list, attachments: list) -> bool:
    """The highlights as picture(s) (the pictures cards of the GUI), one short text line above, then the images."""
    import tempfile
    title = (commit.get("message") or commit["sha"][:7]).splitlines()[0][:200]
    head = f"**{title}** · `{commit['sha'][:7]}`"          # no link: Discord would add a preview under the image
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, png in enumerate(pngs):
                f = Path(tmp) / f"highlights-{i + 1}.png"
                f.write_bytes(png)
                paths.append(f)
            for k in range(0, len(paths), 10):               # Discord accepts 10 files per message
                if k:
                    time.sleep(0.6)
                if not _discord_post({"content": head[:1900]} if k == 0 else {}, paths[k:k + 10]):
                    return False
        if attachments:
            time.sleep(0.6)
            return _discord_post({"content": "🖼 **Images**"}, attachments)
        return True
    except (requests.RequestException, OSError) as exc:
        print(RED(f"  Discord image post failed: {exc}"))
        return False


def send_discord_alert(commit: dict, found: dict, vehicle_names: list, big_deals: list,
                       truncated: bool, attachments: list[Path],
                       shop_details: dict | None = None, details: dict | None = None) -> bool:
    """Post one rich embed per interesting commit. Returns True on success.
    With DISCORD_HIGHLIGHTS_ONLY, only the highlights are sent (a commit without any sends nothing)."""
    hl_only = DISCORD_HIGHLIGHTS_ONLY and details is not None
    if not DISCORD_ATTACH_IMAGES:
        attachments = []
    img_hl = (details or {}).get("__highlights__") or []
    if DISCORD_AS_IMAGE and DISCORD_RENDERER and img_hl:
        try:
            pngs = DISCORD_RENDERER(img_hl)
        except Exception as exc:                     # fall back to embeds rather than losing the alert
            print(RED(f"  Could not render the highlights image ({exc}), sending embeds."))
            pngs = None
        if pngs:
            return send_discord_pngs(commit, pngs, highlight_attachments(commit["sha"], (details or {}).get("__images__") or [])
                                     if DISCORD_ATTACH_IMAGES else [])
    if hl_only:
        hl = [localize_highlight(l) for l in details.get("__highlights__") or []]
        if not hl:
            print(DIM("  Discord: highlights-only mode and no highlight in this commit, nothing sent."))
            return True
        attachments = highlight_attachments(commit["sha"], details.get("__images__") or []) if DISCORD_ATTACH_IMAGES else []
        return send_discord_highlights(commit, hl, attachments, EMBED_COLORS["big"] if big_deals else None)
    sections = []
    hl = [localize_highlight(l) for l in (details or {}).get("__highlights__") or []]
    if details and details.get("__revert__"):
        sections.append(("↩ Revert detected", 0xE74C3C, [highlight_text("↩ " + n) for n in details["__revert__"]]))
    if hl:
        sections += highlight_sections(hl)
    elif details:
        for key, title, col in (("__br__", "📈 BR changes", 0xF39C12), ("__new__", "🆕 New vehicles", 0x57F287)):
            if details.get(key):
                sections.append((title, col, [f"• {l}" for l in details[key]]))
    if not hl:
        br_lines = collect_br_changes(shop_details)
        if br_lines:
            sections.append(("📈 BR changes", 0xF39C12, [f"• {l}" for l in br_lines]))

    overview = []
    for category, entries in found.items():
        names_extract = EXTRACTORS.get(category)
        names = names_extract(entries) if names_extract else []
        line = f"**{category}** ({len(entries)})"
        if names:
            line += " — " + ", ".join(names[:12]) + (f" (+{len(names) - 12})" if len(names) > 12 else "")
        else:
            line += " — " + ", ".join(f"`{STATUS_MARK.get(st, '?')} {pth.split('/')[-1]}`" for st, pth in entries[:4]) \
                + (f" (+{len(entries) - 4})" if len(entries) > 4 else "")
        overview.append(line)
    if overview:
        sections.append(("📂 Changed files by category", 0x6D4AFF, overview))

    if shop_details:
        shop_lines = []
        for path, parsed in shop_details.items():
            lines, _total = format_shop_entries(parsed, limit=40)
            if lines:
                shop_lines.append(f"**{path.split('/')[-1]}**\n" + "\n".join(lines))
        if shop_lines:
            sections.append(("🛒 Shop details", 0xF1C40F, shop_lines))

    if details:                                          # the most detailed part comes last: it is cut first
        for subj, notes in details.items():
            if subj not in SPECIAL_KEYS:
                sections.append((f"🔬 {subj}", 0x3498DB, [f"• {n}" for n in notes]))

    description = commit["message"][:300]
    if vehicle_names:
        description += "\n\n**Vehicles:** " + ", ".join(vehicle_names[:12])
    if big_deals:
        description += "\n\n🔥 **Interesting names:** " + ", ".join(big_deals[:10])
    if truncated:
        description += "\n\n⚠ *File list truncated by GitHub API (3000-file cap, major update — partially analyzed)*"
    n_img = len(found.get("NEW IMAGE", [])) + len(found.get("CHANGED IMAGE", []))
    if n_img > len(attachments):
        description += f"\n\n🖼 +{n_img - len(attachments)} more changed image(s) (local copies in wt_pics)"

    messages = discord_messages(
        commit, sections, f"📦 Datamine commit {commit['sha'][:8]}", description, len(attachments),
        EMBED_COLORS["big"] if big_deals else None, max_messages=DISCORD_MAX_MESSAGES,
        more_hint='Enable "highlights only" or open the commit in the app to see everything.')
    return post_discord_messages(messages, attachments)


# --------------------------------------------------------------------------- #
# State: last anchor + alerted-commits ledger (anti-duplicate)                #
# --------------------------------------------------------------------------- #

def load_state() -> dict:
    """State = {"last_sha": str|None, "alerted": [sha, ...]}"""
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("alerted", [])
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {"last_sha": None, "alerted": []}


def save_state(last_sha: str | None, alerted: list) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Keep only the newest LEDGER_MAX entries.
    alerted = alerted[-LEDGER_MAX:]
    STATE_FILE.write_text(json.dumps(
        {"last_sha": last_sha, "alerted": alerted, "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    ))


# --------------------------------------------------------------------------- #
# Detail extraction                                                           #
# --------------------------------------------------------------------------- #

def classify_changes(files: list) -> dict:
    """Group interesting files per category, keeping status and path.
    A file can match several categories (e.g. '_event.blkx' + flightmodel);
    the first match wins, except EVENT VEHICLE which is checked first."""
    found: dict[str, list] = {}
    for f in files:
        path = f["path"]
        if f["status"] not in ("added", "modified", "renamed"):
            continue
        matched = False
        for category, pattern in INTERESTING_PATTERNS.items():
            if re.search(pattern, path):
                found.setdefault(category, []).append((f["status"], path))
                matched = True
                break
        if not matched and re.search(r"_event\.blkx?$", path):
            found.setdefault("EVENT VEHICLE", []).append((f["status"], path))
    return found


def normalize_categories(found: dict) -> dict:
    """
    Rename NEW* categories when nothing was actually ADDED:
    '~ su_25tm.blkx' is a change to an existing vehicle (Su-25TM is already
    in game), not a new vehicle. Statuses drive the wording:
      - only 'renamed'            -> RENAMED ...
      - otherwise without 'added' -> CHANGED ...
      - mixed added+modified      -> NEW+CHANGED ...
    """
    out: dict[str, list] = {}
    for category, entries in found.items():
        statuses = {st for st, _ in entries}
        if category.startswith("NEW"):
            if "added" not in statuses:
                if statuses == {"renamed"}:
                    category = category.replace("NEW ", "RENAMED ", 1)
                else:
                    category = category.replace("NEW ", "CHANGED ", 1)
            elif statuses != {"added"}:
                category = category.replace("NEW ", "NEW+CHANGED ", 1)
        out.setdefault(category, []).extend(entries)
    return out


def extract_vehicle_names(paths: list) -> list:
    names = set()
    for _, p in paths:
        m = re.search(r"aces\.vromfs\.bin_u/(?:units|tankmodels)/([^/]+)/?", p)
        if not m:
            m = re.search(r"aces\.vromfs\.bin_u/gamedata/(?:flightmodels|groundmodels)/([^/]+?)\.blkx?$", p)
        if m:
            names.add(m.group(1))
    return sorted(names)


def extract_weapon_names(paths: list) -> list:
    names = set()
    for _, p in paths:
        m = re.search(r"gamedata/weapons/[^/]+/([^/]+?)(?:\.blkx?)?$", p)
        if m:
            names.add(m.group(1))
    return sorted(names)


def extract_lang_names(paths: list) -> list:
    names = set()
    for _, p in paths:
        m = re.search(r"lang/\d+/([^/]+)$", p)
        if m:
            names.add(m.group(1))
    return sorted(names)


def image_group(path: str) -> str:
    """Guess what kind of visual this is from its folder."""
    if re.search(r"useriface/(loading|loadingscreens)", path):
        return "loading screen"
    if re.search(r"icons/(shop|market|inventory)", path):
        return "shop/market icon"
    if "vehiclemarks" in path or "emblems" in path or "decals" in path:
        return "skin/marking"
    if "hangar" in path or "preview" in path:
        return "hangar preview"
    if "changelog" in path or "release" in path:
        return "changelog art"
    return "misc art"


EXTRACTORS = {
    "NEW VEHICLE (flight model)": extract_vehicle_names,
    "NEW VEHICLE (tank model)":   extract_vehicle_names,
    "CHANGED VEHICLE (flight model)": extract_vehicle_names,
    "NEW+CHANGED VEHICLE (flight model)": extract_vehicle_names,
    "RENAMED VEHICLE (flight model)": extract_vehicle_names,
    "CHANGED VEHICLE (tank model)":   extract_vehicle_names,
    "NEW+CHANGED VEHICLE (tank model)": extract_vehicle_names,
    "RENAMED VEHICLE (tank model)":   extract_vehicle_names,
    "EVENT VEHICLE":              extract_vehicle_names,
    "SHOP ENTRY (wpcost)":        extract_vehicle_names,
    "NEW WEAPON":                 extract_weapon_names,
    "CHANGED WEAPON":             extract_weapon_names,
    "NEW+CHANGED WEAPON":         extract_weapon_names,
    "RENAMED WEAPON":             extract_weapon_names,
    "LOCALIZATION HINT":          extract_lang_names,
}


def category_is_vehicle(category: str) -> bool:
    return "VEHICLE" in category


# --------------------------------------------------------------------------- #
# Shop entry diff parsing (wpcost.blkx / shop.blkx)                           #
# --------------------------------------------------------------------------- #

def _is_tracked_attr(name: str) -> bool:
    return name in SHOP_DETAIL_ATTRS or bool(BR_ATTR_RE.match(name))


def parse_shop_patch(patch: str, resolve=None) -> dict:
    """
    Parse the unified diff of a shop file into per-entry changes.
    Heuristic: an entry starts at a line like '"key": {' indented <= 2 spaces
    (top level of the dump). The header can be an added (+), removed (-) or
    CONTEXT (space) line: for a MODIFIED entry it is usually context, and we
    must still pick it up so the following +/- lines are attributed to the
    right vehicle. Following +/- lines whose key is tracked (shop attributes
    or economicRank*) are attached to that entry until the next one.
    Returns {key: {"added": bool, "removed": bool, "changes": [(sign, attr, val), ...]}}
    """
    if resolve:                      # wpcost: ignore misaligned big insertions
        patch = drop_big_insertions(patch)
    entries: dict[str, dict] = {}
    current: str | None = None
    ln = 0   # line number in the NEW file (lets `resolve(ln)` find the owning entry)

    for line in patch.splitlines():
        if line.startswith("@@"):
            current = None          # new hunk: its entry header may be out of view
            hm = re.search(r"\+(\d+)", line)
            ln = int(hm.group(1)) - 1 if hm else 0
            continue
        if not line or line[0] not in "+- ":
            continue
        sign, body = line[0], line[1:]
        if sign != "-":
            ln += 1

        m = re.match(r'^(\s*)"([\w.\- ]+)":\s*\{', body)
        if m and len(m.group(1)) <= 2:
            current = m.group(2)
            ent = entries.setdefault(current, {"added": False, "removed": False, "changes": []})
            if sign == "+":
                ent["added"] = True
            elif sign == "-":
                ent["removed"] = True
            continue

        if sign in "+-":
            m2 = re.match(r'^\s*"([\w.\-]+)":\s*"?([^",}\s][^",}]*)"?', body)
            if m2 and _is_tracked_attr(m2.group(1)):
                if current is None and resolve and len(body) - len(body.lstrip()) == 4:
                    # entry header is outside the hunk: look it up in the full file
                    current = resolve(ln if sign == "+" else max(ln, 1))
                    if current:
                        entries.setdefault(current, {"added": False, "removed": False, "changes": []})
                if current:
                    entries[current]["changes"].append((sign, m2.group(1), m2.group(2).strip()))

    return entries


def extract_shop_details(patches: dict, resolve=None) -> dict:
    """{path: parsed_entries} for every shop file whose patch was captured."""
    out = {}
    for path, patch in patches.items():
        if not patch:
            continue
        parsed = parse_shop_patch(patch, resolve if WPCOST_PATH_RE.search(path) else None)
        if parsed:
            out[path] = parsed
    return out


def _attr_str(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def diff_shop_versions(old: dict, new: dict) -> dict:
    """
    Compare two parsed wpcost files (top level = {vehicle: {attr: value}}) and
    return the SAME structure as parse_shop_patch:
    {key: {"added": bool, "removed": bool, "changes": [(sign, attr, val), ...]}}
    Only tracked attributes (shop attrs + economicRank*) with scalar values count.
    """
    def tracked(block: dict) -> dict:
        return {a: v for a, v in block.items()
                if _is_tracked_attr(a) and not isinstance(v, (dict, list))}

    out: dict[str, dict] = {}
    for key in sorted(set(old) | set(new)):
        o = old.get(key) if isinstance(old.get(key), dict) else None
        n = new.get(key) if isinstance(new.get(key), dict) else None
        if o is None and n is None:
            continue
        ent = {"added": o is None, "removed": n is None, "changes": []}
        if o is None:
            ent["changes"] = [("+", a, _attr_str(v)) for a, v in tracked(n).items()]
        elif n is None:
            ent["changes"] = [("-", a, _attr_str(v)) for a, v in tracked(o).items()]
        else:
            to, tn = tracked(o), tracked(n)
            for a in sorted(set(to) | set(tn)):
                if to.get(a) == tn.get(a):
                    continue
                if a in to:
                    ent["changes"].append(("-", a, _attr_str(to[a])))
                if a in tn:
                    ent["changes"].append(("+", a, _attr_str(tn[a])))
            if not ent["changes"]:
                continue
        out[key] = ent
    return out


def diff_wpcost_via_raw(path: str, parent_sha: str, sha: str) -> dict:
    """Fallback for a missing patch: download wpcost at parent and at the commit, compare."""
    new = fetch_raw_json(sha, path)
    if not isinstance(new, dict):
        return {}
    old = fetch_raw_json(parent_sha, path)
    if not isinstance(old, dict):
        return {}
    return diff_shop_versions(old, new)


def _pick_attr(values: list) -> tuple[str, bool]:
    """From [(sign, val), ...] pick the current (+) value; flag an old->new change."""
    plus = [v for s, v in values if s == "+"]
    minus = [v for s, v in values if s == "-"]
    val = plus[-1] if plus else (minus[-1] if minus else "")
    changed = bool(plus and minus and plus[-1] != minus[-1])
    return val, changed


def format_country(raw: str) -> str:
    m = re.fullmatch(r"country_(\w+)", raw)
    return m.group(1).upper() if m else raw


# ---- Battle rating helpers ------------------------------------------------ #

def economic_rank_to_br(raw: str) -> str:
    try:
        return f"{int(float(raw)) / 3 + 1:.1f}"
    except ValueError:
        return raw


def br_mode_label(attr: str) -> str:
    """economicRankTankHistorical -> 'Ground RB', economicRankArcade -> 'Air AB' ..."""
    domain = "Ground" if "Tank" in attr else "Naval" if "Ship" in attr else "Air"
    for key, label in BR_MODE_LABELS:
        if key in attr:
            return f"{domain} {label}"
    return attr[len("economicRank"):] or "BR"


def br_changes(ent: dict) -> list:
    """[(mode, old_br|None, new_br)] for modes whose BR differs.
    old_br is None when the value only appears as an addition (new entry)."""
    attr_map: dict[str, list] = {}
    for s, n, v in ent["changes"]:
        if BR_ATTR_RE.match(n):
            attr_map.setdefault(n, []).append((s, v))
    out = []
    for n, vals in attr_map.items():
        plus = [v for s, v in vals if s == "+"]
        minus = [v for s, v in vals if s == "-"]
        if not plus:
            continue
        new = economic_rank_to_br(plus[-1])
        old = economic_rank_to_br(minus[0]) if minus else None
        if old != new:
            out.append((br_mode_label(n), old, new))
    order = {lab: i for i, (lab, _) in enumerate(BR_MODES)}
    out.sort(key=lambda t: order.get(t[0], 9))
    return out


def format_br(changes: list) -> str:
    """'BR 9.7→10.0 (AB/RB/SB)' if identical everywhere, else 'AB 9.0→9.3 · RB 9.7→10.0'."""
    if not changes:
        return ""
    fmt = lambda o, n: f"{o}→{n}" if o else n
    pairs = {(o, n) for _, o, n in changes}
    if len(pairs) == 1 and len(changes) > 1:
        o, n = next(iter(pairs))
        return f"BR {fmt(o, n)} ({'/'.join(l for l, _, _ in changes)})"
    return " · ".join(f"{l} {fmt(o, n)}" for l, o, n in changes)


def collect_br_changes(shop_details: dict | None) -> list:
    """One line per vehicle whose BR really changed (old -> new)."""
    lines = []
    for parsed in (shop_details or {}).values():
        for key, ent in parsed.items():
            ch = [c for c in br_changes(ent) if c[1] is not None]
            if not ch:
                continue
            try:
                up = any(float(n) > float(o) for _, o, n in ch)
                down = any(float(n) < float(o) for _, o, n in ch)
            except ValueError:
                up = down = False
            arrow = "🔼" if up and not down else "🔽" if down and not up else "↕"
            lines.append(f"{arrow} {key} — {format_br(ch)}")
    return lines


def format_shop_entries(parsed: dict, limit: int = SHOP_DISPLAY_MAX) -> tuple[list, int]:
    """
    Human-readable lines for parsed shop entries:
      + su_25tm — USSR, rank 7, BR 10.0, event: winter_event   ✨NEW
      ~ ju_88g_1_mistel — rank 3->4, BR 3.7→4.0               (modified)
      - old_boat — REMOVED
    Returns (lines (capped at limit), total).
    """
    lines = []
    for key, ent in parsed.items():
        if not (ent["added"] or ent["removed"] or ent["changes"]):
            continue
        attr_map: dict[str, list] = {}
        for s, n, v in ent["changes"]:
            attr_map.setdefault(n, []).append((s, v))

        bits = []
        if "country" in attr_map:
            val, _ = _pick_attr(attr_map["country"])
            bits.append(format_country(val))
        if "rank" in attr_map:
            val, ch = _pick_attr(attr_map["rank"])
            bits.append(f"rank {val}" + (f" (was {attr_map['rank'][0][1]})" if ch else ""))
        br_txt = format_br(br_changes(ent))
        if br_txt:
            bits.append(br_txt)
        if "event" in attr_map:
            val, _ = _pick_attr(attr_map["event"])
            bits.append(f"event: {val}")
        if "eventLabelId" in attr_map:
            val, _ = _pick_attr(attr_map["eventLabelId"])
            bits.append(f"label: {val}")
        if "gift" in attr_map:
            val, _ = _pick_attr(attr_map["gift"])
            bits.append(f"gift: {val}")
        if "costGold" in attr_map:
            val, _ = _pick_attr(attr_map["costGold"])
            bits.append(f"{val} GE")
        elif "cost" in attr_map:
            val, _ = _pick_attr(attr_map["cost"])
            bits.append(f"{val} SL")
        if "showOnlyWhenBought" in attr_map:
            val, _ = _pick_attr(attr_map["showOnlyWhenBought"])
            bits.append("hidden-until-bought" if val.lower() == "true" else "made visible")

        meta = ", ".join(b for b in bits if b)
        if ent["added"] and not ent["removed"]:
            mark, suffix = "+", " ✨NEW"
        elif ent["removed"] and not ent["added"]:
            mark, suffix = "-", " ❌REMOVED"
        else:
            mark, suffix = "~", ""
        line = f"{mark} {key}" + (f" — {meta}" if meta else "") + suffix
        lines.append(line)

    total = len(lines)
    return lines[:limit], total


# --------------------------------------------------------------------------- #
# Terminal rendering (Discord-embed style)                                    #
# --------------------------------------------------------------------------- #

def visible_len(s: str) -> int:
    """Length of a string ignoring ANSI escape sequences (incl. OSC 8)."""
    cleaned = re.sub(r"\033\[[0-9;]*m", "", s)
    cleaned = re.sub(r"\033\]8;;[^\033]*\033\\|\033\]8;;\033\\", "", cleaned)
    return len(cleaned)


def render_alert(commit: dict, found: dict, shop_details: dict | None = None) -> tuple[list, list, list]:
    """Render one commit box; returns (changed image paths, vehicle names, big deals)."""
    inner_lines = []

    all_vehicle_names = set()
    big_deals = []
    changed_images = []

    # Battle rating changes first: that is what people look for.
    br_lines = collect_br_changes(shop_details)
    if br_lines:
        inner_lines.append((BOLD(YELLOW("BR CHANGES")), f"({len(br_lines)})"))
        for l in br_lines[:20]:
            inner_lines.append((CYAN("  " + l), ""))
        if len(br_lines) > 20:
            inner_lines.append((DIM(f"    +{len(br_lines) - 20} more"), ""))

    for category, entries in found.items():
        ext = EXTRACTORS.get(category)
        names = ext(entries) if ext else []
        if category_is_vehicle(category):
            all_vehicle_names.update(names)
            big_deals += [n for n in names if BIG_DEAL_RE.search(n)]

        if "IMAGE" in category:
            groups: dict[str, list] = {}
            for st, p in entries:
                groups.setdefault(image_group(p), []).append((st, p))
            for grp, imgs in sorted(groups.items()):
                added = sum(1 for st, _ in imgs if st == "added")
                inner_lines.append((BOLD(GREEN(f"IMAGE — {grp}")), f"({len(imgs)} files, {added} new)"))
                for st, p in imgs[:4]:
                    raw = f"{RAW_BASE}/{p}"
                    mark = STATUS_MARK.get(st, "?")
                    line = github_link(f"  {mark} {p}", raw)
                    inner_lines.append((line, ""))
                if len(imgs) > 4:
                    inner_lines.append((DIM(f"    +{len(imgs) - 4} more images"), ""))
                changed_images += [p for _, p in imgs]
        else:
            inner_lines.append((BOLD(YELLOW(category)), f"({len(entries)} files)"))
            if names:
                shown = ", ".join(names[:8]) + (f", +{len(names) - 8} more" if len(names) > 8 else "")
                inner_lines.append((CYAN(shown), ""))
            for st, p in entries[:4]:
                mark = STATUS_MARK.get(st, "?")
                line = github_link(f"  {mark} {p}", f"{RAW_BASE}/{p}")
                inner_lines.append((line, ""))
            if len(entries) > 4:
                inner_lines.append((DIM(f"    +{len(entries) - 4} more"), ""))

            # Detailed shop entries parsed from the file's diff.
            if SHOP_PATCH_PATH_RE.search(entries[0][1]):
                matched = {p: shop_details[p] for _, p in entries
                           if shop_details and p in shop_details}
                if matched:
                    for p, parsed in matched.items():
                        lines, total = format_shop_entries(parsed)
                        if not lines:
                            continue
                        inner_lines.append((DIM(f"    ▼ entries in {p.split('/')[-1]}"), ""))
                        for l in lines:
                            color = GREEN if l.startswith("+") else (RED if l.startswith("-") else CYAN)
                            inner_lines.append((color("    " + l), ""))
                        if total > len(lines):
                            inner_lines.append((DIM(f"    +{total - len(lines)} more entries"), ""))
                else:
                    inner_lines.append((DIM("    shop diff details unavailable (patch too large "
                                            "or not provided by the GitHub API)"), ""))

    header = PURPLE(BOLD(f"📦 {commit['message'][:80]}"))
    header = github_link(header, commit["url"])
    meta = DIM(f"Commit by {commit['author']} • {REPO} • {commit['date']} • {commit['sha'][:8]}")

    prefix = MAGENTA(BOLD(f"🔍 New datamine commit ({commit['sha'][:8]})"))
    if all_vehicle_names:
        prefix += CYAN(f"  Vehicles: {', '.join(sorted(all_vehicle_names)[:12])}")
    if big_deals:
        prefix += RED(BOLD(f"  🔥 {', '.join(big_deals[:10])}"))

    print()
    print(prefix)

    content = [(header, ""), (meta, ""), (DIM("Legend: + added   ~ modified   > renamed"), "")] + inner_lines

    content_width = max(visible_len(m) + (visible_len(sub) + 1 if sub else 0) for m, sub in content)
    width = min(content_width + 4, BOX_MAX_WIDTH)

    print(MAGENTA("┌" + "─" * (width + 1) + "┐"))
    for main, sub in content:
        pad = width - visible_len(main) - (visible_len(sub) + 1 if sub else 0) - 3
        pad = max(pad, 0)
        right = f" {sub}" if sub else ""
        print(MAGENTA("│ ") + main + DIM(right) + " " * pad + MAGENTA(" │"))
    print(MAGENTA("└" + "─" * (width + 1) + "┘"))

    return changed_images, sorted(all_vehicle_names), big_deals


# --------------------------------------------------------------------------- #
# Main                                                                        #
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# Detailed analysis (stats / params / UI code / texts)                        #
# --------------------------------------------------------------------------- #

_KV_RE = re.compile(r'^\s*"([\w.\-]+)":\s*(.*?),?\s*$')


def _num(v: str):
    try:
        return float(str(v).strip().strip('"'))
    except ValueError:
        return None


def _fmt_num(v: str) -> str:
    n = _num(v)
    if n is None:
        return str(v).strip().strip('"')
    return f"{n:g}"


def _label(key: str) -> str:
    return KEY_LABELS.get(key, key)


def diff_key_values(patch: str) -> list:
    """Pair '-'/'+' JSON lines having the same key inside each hunk.
    Returns [(kind, key, old, new)] with kind in changed/added/removed."""
    out = []
    for block in re.split(r"(?m)^@@.*$", patch):
        olds: dict[str, list] = {}
        news: dict[str, list] = {}
        order = []
        for line in block.splitlines():
            if not line or line[0] not in "+-":
                continue
            m = _KV_RE.match(line[1:])
            if not m:
                continue
            key, val = m.group(1), m.group(2)
            if val in ("{", "[", ""):
                continue
            (olds if line[0] == "-" else news).setdefault(key, []).append(val)
            if key not in order:
                order.append(key)
        for key in order:
            o, n = olds.get(key, []), news.get(key, [])
            for i in range(max(len(o), len(n))):
                if i < len(o) and i < len(n):
                    if o[i] != n[i]:
                        out.append(("changed", key, o[i], n[i]))
                elif i < len(n):
                    out.append(("added", key, None, n[i]))
                else:
                    out.append(("removed", key, o[i], None))
    return out


def _describe(kind: str, key: str, old, new) -> str:
    lab = _label(key)
    if kind == "added":
        return f"added {lab}: {_fmt_num(new)}"
    if kind == "removed":
        return f"removed {lab} (was {_fmt_num(old)})"
    o, n = _fmt_num(old), _fmt_num(new)
    if key == "name" and re.match(r'^"?[\w.\-]+"?$', str(old).strip()):
        return f"unit: {{{{{str(old).strip().strip(chr(34))}}}}} → {{{{{str(new).strip().strip(chr(34))}}}}}"
    if key in KM_KEYS and _num(old) is not None and _num(new) is not None:
        return f"{lab}: {_num(old) / 1000:g} → {_num(new) / 1000:g} km"
    if key in PCT_KEYS and _num(old) is not None and _num(new) is not None:
        return f"{lab}: {_num(old) * 100:g} → {_num(new) * 100:g}%"
    if key == "Span" and _num(old) is not None and _num(new) is not None:
        return f"{lab}: {o} → {n} m"
    if o in ("true", "false") and n in ("true", "false"):
        return f"{lab}: {o} → {n}"
    a, b = _num(old), _num(new)
    pct = ""
    if a not in (None, 0.0) and b not in (None, 0.0) and (a > 0) == (b > 0):
        pct = f" ({(b - a) / abs(a) * 100:+.0f}%)"
    return f"{lab}: {o} → {n}{pct}"


def _pretty_id(stem: str) -> str:
    return " ".join(w.upper() if len(w) <= 2 else w.capitalize()
                    for w in stem.replace("-", "_").split("_"))


def unit_display_names(ids: list, sha: str) -> dict:
    """{id: English display name} from units.csv at the commit (best effort)."""
    base = lambda i: re.sub(r"_(fcs|radar|turret|early_fcs)$", "", i)
    return lang_names(sha, "units.csv", {i: [f"{i}_shop", i, f"{base(i)}_shop"] for i in ids})


def lang_names(sha: str, csv: str, wanted: dict) -> dict:
    """{id: English text} from lang csv at the commit; wanted = {id: [candidate keys]}."""
    lines = raw_lines(sha, f"lang.vromfs.bin_u/lang/{csv}")
    if not lines or not wanted:
        return {}
    index = {}
    for line in lines:
        m = re.match(r'^"([^"]+)";"([^"]*)"', line)
        if m:
            index[m.group(1)] = m.group(2)
    out = {}
    for ident, keys in wanted.items():
        for k in keys:
            if index.get(k):
                out[ident] = index[k]
                break
    return out


def _lang_notes(patch: str) -> tuple[list, int]:
    """(English text changes [(key, old, new)], number of keys changed only in other languages)."""
    olds, news = {}, {}
    for line in patch.splitlines():
        if not line or line[0] not in "+-" or line.startswith(("+++", "---")):
            continue
        m = re.match(r'^"([^"]+)";"((?:[^"]|"")*)"', line[1:])
        if not m:
            continue
        (olds if line[0] == "-" else news)[m.group(1)] = m.group(2).replace('""', '"')
    text, other = [], 0
    for key in news:
        if key in olds:
            if olds[key] != news[key]:
                text.append((key, olds[key], news[key]))
            else:
                other += 1
        else:
            text.append((key, None, news[key]))
    for key in olds:
        if key not in news:
            text.append((key, olds[key], None))
    return text, other


def _template_entry_notes(patch: str, sha: str, path: str) -> list:
    """Entity-template diffs (templates/inf/weapons.blkx ...): prefix each hunk's notes with
    the entry (e.g. 'browning_m1919a6') found in the full file; gives [] when it can't resolve."""
    resolve = make_header_resolver(sha, path)
    out, hunks = [], re.split(r"(?m)^(?=@@)", patch)
    for h in hunks:
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", h)
        if not m:
            continue
        ln, name, ind = int(m.group(1)) - 1, None, 4
        for line in h.splitlines()[1:]:
            if line[:1] != "-":
                ln += 1
            if line[:1] in "+-" and line[1:].strip():
                ind = _indent(line[1:])
                name = resolve(max(ln, 1), ind)
                break
        sub = blk_notes(h)
        out += [f"{name}: {n}" if name else n for n in sub]
    return out if any(": " in n for n in out) else []


def make_header_resolver(sha: str, path: str):
    """resolve(line_no, attr_indent) -> name of the nearest enclosing `"name": {` header of that line
    (any nesting depth; used for shop.blkx where entries are nested under country/type blocks)."""
    def resolve(ln: int, indent: int):
        lines = raw_lines(sha, path)
        if not lines:
            return None
        for i in range(min(ln, len(lines)) - 2, -1, -1):
            m = re.match(r'^(\s*)"([\w.\- ]+)":\s*\{\s*$', lines[i])
            if m and len(m.group(1)) < indent:
                return m.group(2)
        return None
    return resolve


ECON_LABELS = {"reqExp": "research cost (RP)", "repairCostArcade": "repair cost AB", "repairCostHistorical": "repair cost RB",
               "repairCostSimulation": "repair cost SB", "value": "purchase cost (SL)", "expMul": "RP multiplier",
               "rewardMulArcade": "SL multiplier AB", "rewardMulHistorical": "SL multiplier RB",
               "rewardMulSimulation": "SL multiplier SB"}


def _shop_flag_notes(patch: str, resolve=None, any_indent: bool = False) -> list:
    """Per-entry changes of gift / platform visibility / pack / requirements in shop & wpcost diffs."""
    watched = ("gift", "showByPlatform", "reqAir", "rank", "costGold", "purchaseTrophyGift",
               "showOnlyWhenBought", "hideFeature", "unitClass", "country", "showOnlyWhenResearch") + tuple(ECON_LABELS)
    notes, current = [], None
    changes: dict[str, list] = {}
    ln = 0
    patch = drop_big_insertions(patch)
    for line in patch.splitlines():
        if line.startswith("@@"):
            current = None
            hm = re.search(r"\+(\d+)", line)
            ln = int(hm.group(1)) - 1 if hm else 0
            continue
        if not line or line[0] not in "+- ":
            continue
        sign, body = line[0], line[1:]
        if sign != "-":
            ln += 1
        m = re.match(r'^(\s*)"([\w.\- ]+)":\s*\{', body)
        if m and len(m.group(1)) <= (2 if resolve and not any_indent else 12) \
                and m.group(2) not in ("shop", "country", "rank"):
            current = m.group(2)
            continue
        if sign in "+-":
            m2 = re.match(r'^\s*"(\w+)":\s*"?([^",}]*)"?,?\s*$', body)
            if m2 and m2.group(1) in watched and (m2.group(1) not in ECON_LABELS or _indent(body) == 4):
                ent = current
                if ent is None and resolve and any_indent:
                    ent = resolve(max(ln, 1), _indent(body))
                elif ent is None and resolve and _indent(body) == 4:
                    ent = resolve(max(ln, 1))      # header out of view: find it in the full file
                if ent:
                    changes.setdefault(ent, []).append((sign, m2.group(1), m2.group(2)))
    for ent, lst in changes.items():
        olds = {k: v for s_, k, v in lst if s_ == "-"}
        news = {k: v for s_, k, v in lst if s_ == "+"}
        econ = [f"{ECON_LABELS[k]} {olds[k]} → {news[k]}" for k in ECON_LABELS
                if k in olds and k in news and olds[k] != news[k]]
        if econ:                                   # repair cost AB / RB / SB, purchase cost, multipliers: one line
            notes.append((ent, "economy: " + ", ".join(econ)))
        for k in dict.fromkeys([k for _, k, _ in lst]):
            if k in ECON_LABELS:
                continue
            if k in olds and k in news:
                if olds[k] != news[k]:
                    notes.append((ent, _flag_text(k, olds[k], news[k], "changed")))
            elif k in olds:
                notes.append((ent, _flag_text(k, olds[k], None, "removed")))
            else:
                notes.append((ent, _flag_text(k, None, news[k], "added")))
    return notes


PLATFORM_NAMES = {"pc": "PC", "win32": "Windows", "win64": "Windows", "linux64": "Linux", "macosx": "macOS",
                  "ps4": "PS4", "ps5": "PS5", "xboxOne": "Xbox One", "xboxScarlett": "Xbox Series S/X"}


def _platforms(v: str) -> str:
    return ", ".join(PLATFORM_NAMES.get(x, x) for x in re.split(r"[;,\s]+", v) if x)


def _flag_text(k: str, old, new, kind: str) -> str:
    """Readable wording for the visibility flags, raw 'k: old → new' for the rest."""
    if k == "showOnlyWhenResearch":
        on = (new if kind != "removed" else "false") == "true"
        return "hidden until its research has started" if on else "no longer hidden until research starts"
    if k == "showByPlatform":
        if kind == "added":
            return f"shown only on: {_platforms(new)}"
        if kind == "removed":
            return f"no longer limited to platforms ({_platforms(old)})"
        return f"shown only on: {_platforms(old)} → {_platforms(new)}"
    if kind == "changed":
        return f"{k}: {old or '∅'} → {new or '∅'}"
    if kind == "removed":
        return f"removed {k} ({old or '∅'})"
    return f"added {k}: {new or '∅'}"


def drop_big_insertions(patch: str, limit: int = 60) -> str:
    """Remove hunks that insert > `limit` lines: in a copied/moved entry the diff is misaligned
    and attributes would be credited to the wrong vehicle (handled via the full file instead)."""
    parts = re.split(r"(?m)^(?=@@)", patch)
    keep = [p for p in parts if sum(1 for l in p.splitlines() if l.startswith("+")) <= limit]
    return "".join(keep)


def _indent(body: str) -> int:
    return len(body) - len(body.lstrip())


def _flatten_block(lines: list) -> str:
    """Compact summary of the leaf values of a captured block (['"k": 1,', ...])."""
    out, stack, arr = [], [], None
    for body in lines:
        t = body.strip().rstrip(",")
        m = re.match(r'^"([^"]+)":\s*([\[{])$', t)
        if m:
            stack.append(m.group(1))
            arr = [] if m.group(2) == "[" else None
            continue
        if t in ("[", "{"):                # anonymous nesting (array of arrays): not summarised
            stack.append("?")
            arr = None
            continue
        if t in ("}", "]"):
            if arr is not None and stack and stack[-1] != "?":
                nums = [_fmt_num(x) for x in arr]
                out.append(f"{stack[-1]} {nums[0]}–{nums[1]}" if len(nums) == 2
                           else f"{stack[-1]} {', '.join(nums)}")
                arr = None
            if stack:
                stack.pop()
            continue
        m = re.match(r'^"([^"]+)":\s*(.+)$', t)
        if m and arr is None and m.group(2) not in ("{}", "[]"):
            v = _num(m.group(2))
            if re.match(r"^range\d+$", m.group(1)) and v and v >= 1000:
                out.append(f"{m.group(1)} {v / 1000:g} km")
            else:
                out.append(f"{m.group(1)} {_fmt_num(m.group(2))}")
        elif arr is not None and t:
            arr.append(t)
    return ", ".join(out)


def _collapse_series(items: list) -> str:
    groups: dict = {}
    for it in items:
        groups.setdefault(re.sub(r"\d+", "#", it), []).append(it)
    parts = []
    for g in groups.values():
        parts.append(", ".join(g) if len(g) <= 3 else f"{g[0]} … {g[-1]} ({len(g)})")
    return "; ".join(parts)


def _fmt_lim(name: str, nums: list) -> str:
    n = [_fmt_num(x) for x in nums]
    if re.match(r"^lim\d+$", name) and len(n) == 4:
        return f"between horizontal {n[0]}° and {n[1]}°: {n[2]} / {n[3]}"
    return "[" + ", ".join(n) + "]"


def _array_changes(block: str) -> list:
    """Numeric arrays whose name line is visible in the hunk: old vs new contents."""
    out = []
    lines = [(l[0], l[1:]) for l in block.splitlines() if l and l[0] in "+- "]
    i = 0
    while i < len(lines):
        m = re.match(r'^\s*"([^"]+)":\s*\[\s*$', lines[i][1])
        if m and lines[i][0] == " ":
            j, old, new = i + 1, [], []
            while j < len(lines) and not re.match(r"^\s*\],?\s*$", lines[j][1]):
                sg, b = lines[j]
                t = b.strip().rstrip(",")
                if _num(t) is None:
                    break
                if sg in " -":
                    old.append(t)
                if sg in " +":
                    new.append(t)
                j += 1
            else:
                if old != new and old and new:
                    out.append((m.group(1), old, new))
        i += 1
    return out


def _group_notes(notes: list) -> list:
    """Dedupe, and fold runs of `added xxxYyy: v` sharing a camel-case prefix into one line."""
    notes = list(dict.fromkeys(notes))
    groups: dict = {}
    for n in notes:
        m = re.match(r"^added ([a-z]+[A-Z][a-z]+)([A-Z]\w*): (.*)$", n)
        if m:
            groups.setdefault(m.group(1), []).append((m.group(2), m.group(3), n))
    fold = {k: v for k, v in groups.items() if len(v) >= 3}
    out, done = [], set()
    for n in notes:
        m = re.match(r"^added ([a-z]+[A-Z][a-z]+)([A-Z]\w*): ", n)
        if m and m.group(1) in fold:
            if m.group(1) not in done:
                done.add(m.group(1))
                parts = ", ".join(f"{a} {b}" for a, b, _ in fold[m.group(1)])
                out.append(f"added {m.group(1)} settings: {parts[:170]}")
            continue
        out.append(n)
    return out


def _fold_hp_notes(notes: list) -> list:
    """`hp: 233 → 50 (-79%)`, `hp: 299 → 50 (-83%)` ... one line per new value, so two units getting
    the same rework (different old hp per compartment) still produce identical, mergeable notes."""
    targets: dict = {}
    rest, first = [], {}
    for n in notes:
        m = re.match(r"^hp: [\d.]+ → ([\d.]+)(?: \([+-]\d+%\))?$", n)
        if m:
            targets.setdefault(m.group(1), 0)
            targets[m.group(1)] += 1
            first.setdefault(m.group(1), len(rest))
            rest.append(None)
        else:
            rest.append(n)
    if not targets:
        return notes
    out = []
    for i, n in enumerate(rest):
        if n is not None:
            out.append(n)
            continue
        for tgt, pos in list(first.items()):
            if pos == i:
                out.append(f"compartment hp → {tgt}" if targets[tgt] == 1 else f"{targets[tgt]} compartments: hp → {tgt}")
                del first[tgt]
                break
    return out


def blk_notes(patch: str) -> list:
    """Structure-aware notes for a .blkx diff: added/removed blocks, list entries,
    parts that became (un)hideable in the armour viewer, plus scalar value changes."""
    notes, hid_on, hid_off, list_add, list_del = [], [], [], [], []
    blocks_seen: list = []
    keep = []
    for block in re.split(r"(?m)^@@.*$", patch):
        for name, old, new in _array_changes(block):
            if re.match(r"^lim\d+$", name):
                a, b = _fmt_lim(name, old), _fmt_lim(name, new)
                if len(old) == 4 and old[:2] == new[:2]:
                    notes.append(f"{a} → {_fmt_num(new[2])} / {_fmt_num(new[3])}")
                else:
                    notes.append(f"{name}: {a} → {b}")
            else:
                notes.append(f"{name}: {_fmt_lim(name, old)} → {_fmt_lim(name, new)}")
        lines = [(l[0], l[1:]) for l in block.splitlines() if l and l[0] in "+- "]
        used = set()
        parents: list = []                      # [(indent, name)] from context + changed lines
        for i, (sign, body) in enumerate(lines):
            ind = _indent(body)
            mo = re.match(r'^\s*"([^"]+)":\s*[\{\[]\s*$', body)
            if sign in "+-" and mo and i not in used:
                chunk, depth, j = [], 0, i
                while j < len(lines) and lines[j][0] == sign:
                    chunk.append(lines[j][1])
                    depth += lines[j][1].count("{") + lines[j][1].count("[") \
                        - lines[j][1].count("}") - lines[j][1].count("]")
                    j += 1
                    if depth <= 0:
                        break
                used.update(range(i, j))
                verb = "added" if sign == "+" else "removed"
                if body.rstrip().endswith("["):
                    nums = [t.strip().rstrip(",") for t in chunk[1:] if _num(t.strip().rstrip(",")) is not None]
                    summ = _fmt_lim(mo.group(1), nums) if nums else ""
                    if not summ:
                        strs = re.findall(r'^\s*"([^"]+)",?\s*$', "\n".join(chunk[1:]), re.M)
                        if strs:
                            summ = "[" + ", ".join(strs[:8]) + (f" +{len(strs) - 8}" if len(strs) > 8 else "") + "]"
                    notes.append(f"{verb} {mo.group(1)}" + (f": {summ}" if summ else ""))
                else:
                    body_txt = "\n".join(chunk)
                    kids = re.findall(r'^\s{%d}"([^"]+)": \{' % (ind + 2), "\n".join(chunk[1:]), re.M) \
                        if '"isCategory": true' in "".join(chunk[1:3]) else []
                    if kids:                  # mission trigger group: name its triggers
                        summ = "trigger group: " + ", ".join(kids[:6]) + (f" +{len(kids) - 6}" if len(kids) > 6 else "") \
                            + (" — controls join-in-progress (JIP)" if "missionControlJIP" in body_txt else "")
                    else:
                        summ = _flatten_block(chunk[1:])
                    blocks_seen.append((verb, mo.group(1), summ[:100]))
            elif sign in "+-" and i not in used and re.match(r'^\s*"[^"]*",?\s*$', body):
                (list_add if sign == "+" else list_del).append(body.strip().strip(",").strip('"'))
                used.add(i)
            elif sign in "+-" and i not in used and re.match(r'^\s*"hidableInViewer":\s*true', body):
                par = next((n for pi, n in reversed(parents) if pi < ind), "?")
                (hid_on if sign == "+" else hid_off).append(par)
                used.add(i)
            if mo and i not in used or (mo and sign == " "):
                parents = [(pi, n) for pi, n in parents if pi < ind] + [(ind, mo.group(1))]
        keep.extend(f"{sg}{b}" for i, (sg, b) in enumerate(lines) if i not in used and sg in "+-")
    gb: dict = {}
    for verb, name, summ in blocks_seen:
        gb.setdefault((verb, re.sub(r"\d+", "#", name), summ), []).append(name)
    for (verb, _, summ), names_ in gb.items():
        label = names_[0] if len(names_) == 1 else f"{len(names_)} blocks {names_[0]} … {names_[-1]}"
        notes.append(f"{verb} {label}" + (f": {summ}" if summ else ""))
    list_add = list(dict.fromkeys(list_add))
    list_del = list(dict.fromkeys(list_del))
    moved = set(list_add) & set(list_del)
    la = [x for x in list_add if x not in moved]
    ld = [x for x in list_del if x not in moved]
    if hid_on:
        notes.append(f"can now be hidden in the armour viewer: {', '.join(hid_on[:8])}"
                     + (f" (+{len(hid_on) - 8})" if len(hid_on) > 8 else ""))
    if hid_off:
        notes.append(f"can no longer be hidden in the armour viewer: {', '.join(hid_off[:8])}")
    if ld:
        notes.append(f"removed {len(ld)} list entr{'y' if len(ld) == 1 else 'ies'}: {_collapse_series(ld)}")
    if la:
        notes.append(f"added {len(la)} list entr{'y' if len(la) == 1 else 'ies'}: {_collapse_series(la)}")
    notes.extend(_describe(*c) for c in diff_key_values("@@\n" + "\n".join(keep)))
    notes = _fold_hp_notes(notes)
    if re.search(r'(?m)^\+\s+"hull": \{', patch) and re.search(r'(?m)^\+\s+"kill": true', patch):
        notes = [n for n in notes if not n.startswith("added hull:")]
        notes.insert(0, "penetrating the hull is now fatal")
    return _group_notes(notes)


_LOADOUT_BLOCK_RE = re.compile(r"^(added|removed) (?:\d+ blocks )?(ShowNodes|Weapon|BannedWeaponPreset)\b")


def condense_loadout_notes(notes: list) -> list:
    """A new weapon loadout shows up in a flight model as dozens of ShowNodes / Weapon
    blocks (one per pylon). Replace them by ONE line naming the weapons and presets."""
    keep, blocks, weapons, presets, dm_names = [], [0, 0], {}, [], []
    # the three 'image in progress' placeholder attributes disappear together when a vehicle gets its real art
    ph = [n for n in notes if re.match(r"^removed custom(ClassIco|Image|TooltipImage) \(was .*image_in_progress", n)]
    if ph:
        notes = [n for n in notes if n not in ph]
        notes.insert(0, "\"image in progress\" placeholder removed (real icon/image now set)")
    for n in notes:
        m = _LOADOUT_BLOCK_RE.match(n)
        if m:
            blocks[0 if m.group(1) == "added" else 1] += 1
            w = re.search(r"blk gamedata/weapons/[^/]+/([\w.\-]+?)(?:\.blk)?(?:,|$)", n)
            if w:
                weapons[w.group(1)] = weapons.get(w.group(1), 0) + 1
            continue
        nm = re.match(r"^added name: (\S+)$", n)
        if nm:
            (dm_names if nm.group(1).endswith("_dm") else presets).append(nm.group(1))
            continue
        if re.match(r"^added blk: gamedata/flightModels/weaponPresets/", n) \
                or re.match(r"^\*\+\d+ more\*$", n):
            continue                       # redundant with the preset name / cap marker
        keep.append(n)
    out = keep
    if dm_names:
        out.append(f"added damage parts: {', '.join(dict.fromkeys(dm_names))}")
    if blocks[0] or blocks[1] or presets:
        bits = []
        if presets:
            # presets come as '<plane>_<loadout>' and '<loadout>': keep the short ones
            pres = list(dict.fromkeys(presets))
            short = [p for p in pres if not any(q != p and p.endswith("_" + q) for q in pres)] or pres
            bits.append("loadout" + ("s" if len(short) > 1 else "") + ": " + ", ".join(short[:4])
                        + (f" (+{len(short) - 4})" if len(short) > 4 else ""))
        if weapons:
            bits.append("weapons: " + ", ".join(f"{k} ×{v}" if v > 1 else k
                                                 for k, v in sorted(weapons.items(), key=lambda kv: -kv[1])[:4]))
        sums = []
        if blocks[0]:
            sums.append(f"+{blocks[0]} pylon/weapon blocks")
        if blocks[1]:
            sums.append(f"−{blocks[1]}")
        out.insert(0, "loadout changes — " + "; ".join(bits + [" ".join(sums)] if sums else bits))
    return out


def condense_weather_notes(notes: list) -> list:
    """A whole weather preset added at once = 12 'added <state>: …' lines: one line instead."""
    added = [m.group(1) for n in notes if (m := re.match(r"^added (\w+): ", n))]
    if len(added) < 4:
        return notes
    rest = [n for n in notes if not re.match(r"^added \w+: ", n)]
    return [f"new weather states ({len(added)}): {', '.join(added)}"] + rest


def regional_notes(path: str, patch: str) -> dict:
    """Decals, skins, promo banners and event schedules from the regional/dldata files."""
    out: dict = {}
    base = path.split("/")[-1]
    if base == "downloadable_decals.blkx":
        for m in re.finditer(r'(?m)^\+  "([^"]+)": \{', patch):
            out.setdefault("New decals", []).append(m.group(1))
    elif base == "downloadable_skins.blkx":
        seen = []
        for block in re.split(r"(?m)^@@.*$", patch):
            if not re.search(r"(?m)^[+-]", block):
                continue
            model = re.search(r'"modelName": "([^"]+)"', block)
            skin = re.search(r'"mangledID": "([^"]+)"', block)
            added = re.search(r'(?m)^\+\s+"modelName"', block)
            label = f"{model.group(1) if model else '?'} / {skin.group(1) if skin else '?'}"
            verb = "new skin" if added else "skin textures updated"
            if (verb, label) not in seen:
                seen.append((verb, label))
        for verb, label in seen:
            out.setdefault("Skins", []).append(f"{verb}: {label}")
    elif base == "gui_regional.blkx":
        for m in re.finditer(r'(?ms)^\+\s+"(\w+)": \{\n\+\s+"name": "([^"]+)"', patch):
            out.setdefault("Popups", []).append(f"new popup: {m.group(2)}")
        for m in re.finditer(r'(?ms)^\+\s+\{\n(.*?)^\+\s+\}', patch):
            text = re.search(r'"text": "([^"]+)"', m.group(1))
            st = re.search(r'"startTime": "([^"]+)"', m.group(1))
            en = re.search(r'"endTime": "([^"]+)"', m.group(1))
            if text:
                out.setdefault("Promo banners", []).append(
                    f"{text.group(1)}" + (f" ({st.group(1)[:10]} → {en.group(1)[:10]})" if st and en else ""))
    elif base == "unlocks_ext.blkx" and unlock_notes(patch):
        out.setdefault("Event unlocks", []).extend(unlock_notes(patch))
    elif base == "unlocks_ext.blkx":
        ids = len(re.findall(r'(?m)^\+\s+"id": ', patch))
        dates = len(re.findall(r'(?m)^\+\s+"(?:beginDate|endDate)"', patch))
        added = len(re.findall(r'(?m)^\+\s+"id": ', patch)) - len(re.findall(r'(?m)^-\s+"id": ', patch))
        out.setdefault("Event unlocks", []).append(
            f"{ids} unlock id(s) rewritten, {dates} date(s) changed"
            + (f", net {added:+d} entries" if added else "")
            + " (schedule reshuffle: " + ", ".join(
                dict.fromkeys(re.findall(r'(?m)^\+\s+"id": "([^"]+)"', patch))).__str__()[:90] + ")")
    return out


def _shop_moves(patch: str) -> list:
    """Entries removed at one place and re-added at another in a shop diff:
    [(id, previous sibling in the old order, next sibling in the new order)]."""
    seqs = []
    for block in re.split(r"(?m)^@@.*$", patch):
        seqs.append([(l[0], l[1:]) for l in block.splitlines() if l and l[0] in "+- "])
    hdr = re.compile(r'^(\s*)"([\w.\- ]+)":\s*\{')
    added, removed = {}, {}
    for si, seq in enumerate(seqs):
        for i, (sg, b) in enumerate(seq):
            m = hdr.match(b)
            if m and sg in "+-" and len(m.group(1)) <= 12 and m.group(2) not in ("shop", "country"):
                (added if sg == "+" else removed)[m.group(2)] = (si, i, len(m.group(1)))
    out = []
    for ent in added:
        if ent not in removed:
            continue
        si, i, ind = added[ent]
        nxt = next((hdr.match(b).group(2) for sg, b in seqs[si][i + 1:]
                    if sg in " +" and hdr.match(b) and len(hdr.match(b).group(1)) == ind), None)
        rs, ri, rind = removed[ent]
        prev = next((hdr.match(b).group(2) for sg, b in reversed(seqs[rs][:ri])
                     if sg in " -" and hdr.match(b) and len(hdr.match(b).group(1)) == rind), None)
        out.append((ent, prev, nxt))
    return out


TAG_NOTES = {
    ("not_in_dynamic_campaign", "-"): "can now appear in dynamic campaigns",
    ("not_in_dynamic_campaign", "+"): "can no longer appear in dynamic campaigns",
    ("hideBrForVehicle", "-"): "BR is no longer hidden",
    ("hideBrForVehicle", "+"): "BR is now hidden",
}


def unittag_notes(patch: str, resolve=None) -> list:
    """[(entry id, note)] for added/removed tags in unittags.blkx (a tag removed and re-added
    in the same entry is a layout change, not a change)."""
    signs: dict = {}
    ln = 0
    cur_hdr = None
    for line in patch.splitlines():
        if line.startswith("@@"):
            hm = re.search(r"\+(\d+)", line)
            ln = int(hm.group(1)) - 1 if hm else 0
            cur_hdr = None
            continue
        if not line or line[0] not in "+- ":
            continue
        sign, body = line[0], line[1:]
        if sign != "-":
            ln += 1
        hm2 = re.match(r'^  "([^"]+)": \{', body)
        if hm2:
            cur_hdr = hm2.group(1)
            continue
        m = re.match(r'^\s+"(\w+)": true,?\s*$', body)
        if sign in "+-" and m:
            ent = cur_hdr or (resolve(max(ln, 1)) if resolve else None) or "?"
            signs.setdefault((ent, m.group(1)), set()).add(sign)
    out = []
    for (ent, tag), sg in signs.items():
        if len(sg) != 1:
            continue
        sign = next(iter(sg))
        out.append((ent, TAG_NOTES.get((tag, sign)) or f"tag {'added' if sign == '+' else 'removed'}: {tag}"))
    return out


def game_settings_notes(patch: str) -> list:
    """Changes in game_settings.blkx, grouped per enclosing block. A visibility/role condition that
    goes from a list of roles/permissions to "" means the feature is no longer restricted
    (e.g. SpecialShips: role_GAIJIN/role_DEVELOPER/... -> "" = open to everybody)."""
    vals: dict = {}                     # (block, key, sign) -> list of values (a list-valued key keeps its items)
    order: list = []
    for hunk in re.split(r"(?m)^@@.*$", patch):
        stack: list = []                # [(indent, name)]
        open_list = None                # (key, sign, parent) while reading the items of a "key": [ ... ]
        for line in hunk.splitlines():
            if not line or line[0] not in "+- ":
                continue
            sign, body = line[0], line[1:]
            t = body.strip()
            ind = _indent(body)
            if open_list:
                if t.startswith("]"):
                    open_list = None
                    continue
                item = t.rstrip(",").strip('"')
                if item:
                    vals.setdefault(open_list, []).append(item)
                continue
            mh = re.match(r'^"([^"]+)":\s*([\{\[])\s*$', t)
            if mh:
                parent = stack[-1][1] if stack else "?"
                while stack and stack[-1][0] >= ind:
                    stack.pop()
                parent = stack[-1][1] if stack else "?"
                if mh.group(2) == "[" and sign in "+-":
                    open_list = (parent, mh.group(1), sign)
                    if open_list not in order:
                        order.append(open_list)
                    vals.setdefault(open_list, [])
                else:
                    stack.append((ind, mh.group(1)))
                continue
            if t in ("},", "}"):
                continue
            ms = re.match(r'^"([^"]+)":\s*(.*?),?$', t)
            if ms and sign in "+-":
                while stack and stack[-1][0] >= ind:
                    stack.pop()
                parent = stack[-1][1] if stack else "?"
                k = (parent, ms.group(1), sign)
                vals[k] = [ms.group(2).strip('"')]
                if k not in order:
                    order.append(k)
    notes: list = []
    seen: set = set()
    for parent, key, _ in order:
        if (parent, key) in seen:
            continue
        seen.add((parent, key))
        old, new = vals.get((parent, key, "-")), vals.get((parent, key, "+"))
        fmt = lambda v: ("none" if not v or v == [""] else ", ".join(v[:4]) + (f" (+{len(v) - 4})" if len(v) > 4 else ""))
        if old is not None and new is not None:
            if old == new:
                continue
            if key == "condition" and (new == [""] or not new):
                notes.append(f"{parent}: no longer restricted (condition was: {fmt(old)})")
            elif key == "condition" and (old == [""] or not old):
                notes.append(f"{parent}: now restricted to: {fmt(new)}")
            else:
                notes.append(f"{parent}.{key}: {fmt(old)} → {fmt(new)}")
        elif new is not None:
            notes.append(f"{parent}: added {key}: {fmt(new)}")
        else:
            notes.append(f"{parent}: removed {key} (was {fmt(old)})")
    return notes


def nut_mapping_note(patch: str):
    """One-line summary when a .nut diff only adds entries of a `name = VALUE` table
    (e.g. exp_ship/exp_ca_ship/... = DS_UT_SHIP in ranks_common_shared.nut)."""
    adds = re.findall(r"(?m)^\+\s+(\w+)\s*=\s*(\w+)\s*,?\s*$", patch)
    if not adds or re.search(r"(?m)^-\s*\S", patch):
        return None
    groups: dict = {}
    for k, v in adds:
        groups.setdefault(v, []).append(k)
    return "; ".join(f"added {', '.join(ks[:8])} → {v}" for v, ks in groups.items())


def mission_notes(patch: str) -> list:
    """Renamed blocks (e.g. a vehicle replaced by another one in a mission)."""
    out, prev = [], None
    for line in patch.splitlines():
        m = re.match(r'^([+-])\s+"([^"]+)": \{', line)
        if m and m.group(1) == "-":
            prev = m.group(2)
        elif m and m.group(1) == "+" and prev:
            if prev != m.group(2):                      # "variables" → "variables" says nothing
                out.append(f"{{{{{prev}}}}} → {{{{{m.group(2)}}}}}")
            prev = None
        elif not line.startswith("-"):
            prev = None
    return out


COUNTRY_CODES = {"usa": "USA", "germany": "GER", "ussr": "USSR", "britain": "GBR", "japan": "JPN",
                 "china": "CHN", "italy": "ITA", "france": "FRA", "sweden": "SWE", "israel": "ISR"}
SPECIAL_KEYS = ("__highlights__", "__images__", "__revert__", "__new__", "__br__")   # report blocks that are not ordinary sections
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX"}


def _vehicle_facts(attrs: dict, shop_text: str, ent: str) -> tuple:
    cc = COUNTRY_CODES.get(attrs.get("country", "").replace("country_", ""), "")
    facts = []
    if attrs.get("rank", "").isdigit():
        facts.append(f"tier {ROMAN.get(int(attrs['rank']), attrs['rank'])}")
    ranks = [attrs.get(k) for k in ("economicRankArcade", "economicRankHistorical", "economicRankSimulation")]
    if all(r and r.isdigit() for r in ranks):
        br = [_br(int(r)) for r in ranks]
        facts.append(f"BR: {br[0]}" if len(set(br)) == 1 else f"BR: AB {br[0]} / RB {br[1]} / SB {br[2]}")
    if attrs.get("showOnlyWhenBought") == "true":
        sm = re.search(r'(?ms)^[+-]\s+"%s": \{\n(.*?)^[+-]\s+\}' % re.escape(ent), shop_text)
        plat = re.search(r'"showByPlatform": "([^"]+)"', sm.group(1)) if sm else None
        if plat:
            facts.append(f"hidden unless the player owns it (shown on {plat.group(1).replace(';', ', ')})")
        else:
            facts.append("hidden unless the player owns it" + (" (all platforms)" if sm or not shop_text else ""))
    if attrs.get("spawnType") == "human" and attrs.get("isPresentInShop") == "false":
        facts += ["hidden", "no tech-tree data"]          # infantry kit not placed in the shop tree
    if attrs.get("costGold", "").isdigit() and int(attrs["costGold"]) > 0:
        facts.append(f"premium: {attrs['costGold']} GE")
    if attrs.get("gift"):
        facts.append(f"gift vehicle ({attrs['gift']})")
    elif attrs.get("showOnlyWhenBought") == "true" and not (
            attrs.get("costGold", "").isdigit() and int(attrs["costGold"]) > 0):
        facts.append("event or pack premium")
    return cc, facts


def _top_attrs(lines: list, name: str) -> dict:
    span = _entry_span(lines, name, len(lines))
    if not span:
        return {}
    return {k: v.strip().strip('"') for i in range(span[0], span[1])
            for k, v in re.findall(r'^    "(\w+)": ([^{\[\n]+?),?$', lines[i])}


def _attrs_from_patch(patch: str, name: str, sign: str) -> dict:
    """Top-level attributes of an entry whose whole block is added ('+') or removed ('-') in a diff."""
    m = re.search(r'(?ms)^\%s  "%s": \{\n(.*?)^\%s  \},?$' % (sign, re.escape(name), sign), patch)
    if not m:
        return {}
    return {k: v.strip().strip('"') for k, v in
            re.findall(r'(?m)^\%s    "(\w+)": ([^{\[\n]+?),?$' % sign, m.group(1))}


def new_vehicles(files: list, sha: str = "", parent_sha: str | None = None) -> tuple:
    """(added, removed): {id: (country code, [facts])} for wpcost entries whose HEADER is added /
    removed in this commit. Attributes come from the full file (the diff of a copied entry is
    misaligned), so that file is downloaded once (twice when something was removed)."""
    wf = next((f for f in files if WPCOST_PATH_RE.search(f["path"]) and f.get("patch")), None)
    if not wf:
        return {}, {}
    add_ids = re.findall(r'(?m)^\+  "([^"]+)": \{', wf["patch"])
    del_ids = re.findall(r'(?m)^-  "([^"]+)": \{', wf["patch"])
    added = [i for i in add_ids if i not in del_ids]
    removed = [i for i in del_ids if i not in add_ids]
    shop = "\n".join(f.get("patch", "") for f in files if re.search(r"config/shop\.blkx?$", f["path"]))
    out = ({}, {})
    for idx, (ids, ref) in enumerate(((added, sha), (removed, parent_sha))):
        if not ids or not ref:
            continue
        lines = raw_lines(ref, wf["path"])
        for ent in ids:
            if lines:
                attrs = _top_attrs(lines, ent)
            else:                                   # offline / download failed: read the entry from the diff
                attrs = _attrs_from_patch(wf["patch"], ent, "+" if idx == 0 else "-")
            if "unitClass" in attrs or "rank" in attrs:
                out[idx][ent] = _vehicle_facts(attrs, shop, ent)
    return out


RANK_KINDS = {"Aircraft": "aircraft", "Tank": "ground vehicles", "Boat": "boats", "Ship": "ships", "Helicopter": "helicopters"}


def rank_req_notes(patch: str, lines: list | None) -> list:
    """rank.blkx: how many vehicles of a tier must be bought to unlock the next one, per country and kind."""
    out, old, ln = [], {}, 0
    for line in patch.splitlines():
        if line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            ln, old = (int(m.group(1)) - 1 if m else 0), {}
            continue
        if not line or line[0] not in "+- ":
            continue
        sign, body = line[0], line[1:]
        if sign != "-":
            ln += 1
        m = re.match(r'^\s*"needBuyToOpenNextInEra([A-Za-z]+?)(\d+)": (\d+),?\s*$', body)
        if not m:
            continue
        key = (m.group(1), m.group(2))
        if sign == "-":
            old[key] = int(m.group(3))
        elif sign == "+" and key in old and old[key] != int(m.group(3)):
            cc = "?"
            for i in range(min(ln, len(lines or [])) - 1, -1, -1):
                mc = re.match(r'^ {4}"country_(\w+)": \{', lines[i])
                if mc:
                    cc = COUNTRY_CODES.get(mc.group(1), mc.group(1).upper())
                    break
            out.append(f"{cc} {RANK_KINDS.get(key[0], key[0].lower())} tier {ROMAN.get(int(key[1]), key[1])}: "
                       f"{old[key]} → {m.group(3)}")
    return out


def hangar_notes(patch: str) -> list:
    """Vehicles added to / removed from the premium advertisement list of the hangar."""
    out = []
    for sign, verb in (("+", "advertises"), ("-", "no longer advertises")):
        names = []
        for m in re.finditer(r'(?ms)^\%s\s+\{\n(.*?)^\%s\s+\}' % (sign, sign), patch):
            blk = m.group(1)
            u = re.search(r'"unitName": "([^"]+)"', blk)
            if not u:
                continue
            c = re.search(r'"country": "country_(\w+)"', blk)
            r = re.findall(r'^\%s\s+(\d+),?\s*$' % sign, blk, re.M)
            tier = lambda x: ROMAN.get(int(x), x)
            names.append("{{" + u.group(1) + "}}" + (f" [{COUNTRY_CODES.get(c.group(1), c.group(1).upper())}]" if c else "")
                         + (f" (tier {tier(r[0])} – {tier(r[1])})" if len(r) >= 2 else ""))
        if names:
            out.append(f"{verb}: " + ", ".join(names[:8]))
    return out


def _added_unlock_objects(patch: str) -> list:
    """Parse the unlock objects added by a patch ('+' blocks) into dicts."""
    objs = []
    cur = None
    for line in patch.splitlines():
        if line.startswith("+") and re.match(r"^\+\s{4}\{\s*$", line):
            cur = ["{"]
        elif cur is not None and line.startswith("+"):
            if re.match(r"^\+\s{4}\},?\s*$", line):
                txt = "\n".join(cur) + "}"
                try:
                    objs.append(json.loads(txt))
                except ValueError:
                    pass
                cur = None
            else:
                cur.append(line[1:])
        elif cur is not None:
            cur = None
    return objs


def _unlock_condition(o: dict) -> str:
    mode = o.get("mode") or {}
    if isinstance(mode, list):
        mode = mode[0] if mode else {}
    if not isinstance(mode, dict) or not mode:
        return ""
    bits = []
    typ = mode.get("type", "")
    num = mode.get("num")
    label = {"awardDamage": "damage", "killedPlayersScore": "players defeated", "killCount": "kills",
             "kills": "kills", "playerKills": "kills"}.get(typ, typ)
    mul = mode.get("mulArcade")
    if isinstance(num, (int, float)) and isinstance(mul, (int, float)) and mul > 0 and typ in (
            "awardDamage", "killedPlayersScore"):
        # the game shows the requirement divided by the mode multiplier (62 / 5 → 13 players defeated)
        shown = math.ceil(num / mul) if typ == "killedPlayersScore" else round(num / mul)
        bits.append(f"{shown:,} {label}".replace(",", " "))
    elif num is not None:
        bits.append(f"{num:,} {label}".replace(",", " ") if isinstance(num, int) else f"{num} {label}")
    elif typ:
        bits.append(typ)
    return ", ".join(bits)


def added_unlock_ids(patch: str) -> dict:
    """{unlock id: type} of the unlocks a diff of unlocks.blkx really adds (ids that only move are ignored)."""
    gone = set(re.findall(r'(?m)^-\s+"id": "([^"]+)"', patch))
    ids = {o["id"]: o.get("type", "") for o in _added_unlock_objects(patch) if o.get("id") and o["id"] not in gone}
    for ident, typ in re.findall(r'(?m)^\+\s+"id": "([^"]+)",\n(?:\+.*\n){0,3}?\+\s+"type": "([^"]+)"', patch):
        if ident not in gone:
            ids.setdefault(ident, typ)
    return ids


def _added_block_attrs(patch: str, ent: str, keys: tuple) -> dict:
    """Top-level attributes of an entry that a diff adds as a whole block."""
    m = re.search(r'(?ms)^\+([ ]*)"%s": \{\n(.*?)^\+\1\},?$' % re.escape(ent), patch or "")
    if not m:
        return {}
    ind = m.group(1) + "  "
    return {k: v.strip().strip('"') for k, v in
            re.findall(r'(?m)^\+%s"(%s)": ([^{\[\n]+?),?$' % (re.escape(ind), "|".join(keys)), m.group(2))}


def _hl_wnames(names: list) -> str:
    """"6 weapons ({{w:a}}, {{w:b}}, {{w:c}}, +3)" for a long list, the plain names for a short one (placeholders resolved later)."""
    names = list(dict.fromkeys(names))
    shown = ", ".join("{{w:" + n + "}}" for n in names[:3])
    return f"{len(names)} weapons ({shown}, +{len(names) - 3})" if len(names) > 4 else ", ".join("{{w:" + n + "}}" for n in names)


def _unq(x: str) -> str:
    """One pair of wrapping quotes removed ('"Looking into 2027" decal' keeps its own inner quotes)."""
    x = x.strip()
    return x[1:-1] if len(x) >= 2 and x[0] in '"“' and x[-1] in '"”' else x


def _pretty_banner(name: str) -> str:
    """'#unlocks/chapter/aerosledge' (an untranslated loc key) → 'Aerosledge'; real titles are left alone."""
    if not name.startswith("#"):
        return name
    return name.rsplit("/", 1)[-1].replace("_", " ").strip().title() or name


_HL_DESC_RE = re.compile(r"(/desc|_desc|/short|_short|/descr|/tooltip)$")
_HL_LANG = {"decals": ("🎨", "decal"), "titles": ("🏷️", "title"), "medals": ("🏅", "medal"),
            "icons": ("🎨", "profile picture"), "achievements": ("🏅", "achievement"),
            "battlepass": ("🎁", "battle pass item"), "streaks": ("🎁", "streak")}
_HL_UNLOCK_TYPE = {"decal": "decals", "title": "titles", "medal": "medals", "icon": "icons"}
_IMG_EXT_RE = re.compile(r"\.(png|jpe?g|webp|svg|dds)$", re.I)


_SND_KEY_RE = re.compile(r'^[-+](\s*)"(sfx\w*|sound\w*|\w*[Ss]ound\w*)": "([^"]*)",?$')


_SND_EVENT_KEY_RE = re.compile(r"^(?:event\w*|sfx\w*|sound\w*)$")


def _snd_summary(node) -> str:
    """"(path: aircraft/engines; events: a, b, +2)" for a sound definition (dict), "" when nothing to say."""
    if not isinstance(node, dict):
        return ""
    path, events = None, []

    def walk(n):
        nonlocal path
        for k, v in n.items():
            if isinstance(v, dict):
                walk(v)
            elif isinstance(v, str) and v:
                if k == "path" and path is None:
                    path = v
                elif _SND_EVENT_KEY_RE.match(k) and v not in events:
                    events.append(v)
    walk(node)
    parts = []
    if path:
        parts.append(f"path: {path}")
    if events:
        parts.append("events: " + ", ".join(events[:4]) + (f", +{len(events) - 4}" if len(events) > 4 else ""))
    return f" ({'; '.join(parts)})" if parts else ""


def _snd_val(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":")) if isinstance(v, (list, dict, bool)) else str(v)


def _snd_join(items: list) -> str:
    """Items joined with "; " (a lone item gets a trailing "; " so that split_highlight keeps its commas)."""
    return "; ".join(items) + ("; " if len(items) == 1 else "")


def _snd_changes(old, new, trail: tuple = ()) -> list:
    """Item lines for what differs between two sound_studio nodes (recursive, in file order). Entries that
    were added / removed under the same parent are grouped in one item."""
    items: list = []
    where = " › ".join(trail)
    pre = f"{where} › " if where else ""
    gone = [k for k in old if k not in new]
    came = [k for k in new if k not in old]
    if gone:
        items.append(f"− {pre}" + ", ".join(f"{k}{_snd_summary(old[k])}".replace("; ", ", ") for k in gone))
    if came:
        items.append(f"+ {pre}" + ", ".join(
            (f"{k}{_snd_summary(new[k])}" if isinstance(new[k], dict) else f"{k} = {_snd_val(new[k])}")
            .replace("; ", ", ") for k in came))
    for k in old:
        if k in new and old[k] != new[k]:
            if isinstance(old[k], dict) and isinstance(new[k], dict):
                items.extend(_snd_changes(old[k], new[k], trail + (k,)))
            else:
                items.append(f"{pre}{k}: {_snd_val(old[k])} → {_snd_val(new[k])}".replace("; ", ", "))
    return items


def sound_studio_diff(old: dict, new: dict) -> list:
    """🔊 lines describing sound_studio.blkx between two versions: new / removed sound definitions with their
    path and events, new / removed settings, then every change inside the sections that exist on both sides."""
    hl: list = []
    for word, src, other in (("new", new, old), ("removed", old, new)):
        defs = [k for k in src if k not in other and isinstance(src[k], dict)]
        sets = [k for k in src if k not in other and not isinstance(src[k], dict)]
        if defs:
            hl.append(f"🔊 {len(defs)} {word} sound definition{'s' if len(defs) > 1 else ''} in sound_studio.blkx: "
                      + _snd_join([f"{k}{_snd_summary(src[k])}".replace("; ", ", ") for k in defs]))
        if sets:
            hl.append(f"🔊 {len(sets)} {word} sound setting{'s' if len(sets) > 1 else ''} in sound_studio.blkx: "
                      + _snd_join([f"{k} = {_snd_val(src[k])}" for k in sets]))
    for k in old:
        if k in new and old[k] != new[k]:
            if isinstance(old[k], dict) and isinstance(new[k], dict):
                items = _snd_changes(old[k], new[k])
            else:
                items = [f"{_snd_val(old[k])} → {_snd_val(new[k])}"]
            if items:
                hl.append(f"🔊 {k} in sound_studio.blkx ({len(items)} change{'s' if len(items) > 1 else ''}): "
                          + _snd_join(items))
    return hl


def sound_notes(files: list, sha: str | None = None, parent_sha: str | None = None) -> list:
    """🔊 lines: new / removed entries and bank assets in sound_studio.blkx, plus sound path / event
    changes (sfxPathStudio, sound_pathStudio, sfxEvent, sound…) in every other file. With sha and parent_sha,
    sound_studio.blkx is compared structurally (both versions are downloaded): every added, removed and
    changed value is listed; without them the patch is parsed instead."""
    hl: list = []
    for f in files:
        patch = f.get("patch") or ""
        base = Path(f["path"]).name
        if base == "sound_studio.blkx" and sha and parent_sha and f.get("status") == "modified":
            old, new = fetch_raw_json(parent_sha, f["path"]), fetch_raw_json(sha, f["path"])
            if isinstance(old, dict) and isinstance(new, dict):          # works even when GitHub sent no patch
                hl.extend(sound_studio_diff(old, new))
                continue
        if not patch or not f["path"].endswith(".blkx"):
            continue
        if base == "sound_studio.blkx":
            for sign, word in (("+", "new"), ("-", "removed")):
                stack, found = [], []
                for ln in patch.splitlines():
                    if not ln.startswith(sign):
                        continue
                    m = re.match(r'^.(\s*)"([^"]+)": \{$', ln)
                    if m:
                        stack.append([len(m.group(1)), m.group(2), {}])
                        continue
                    m = re.match(r'^.(\s*)"(path|event|time)": ("[^"]*"|[\d.]+),?$', ln)
                    if m and stack:
                        stack[-1][2][m.group(2)] = m.group(3).strip('"')
                    m = re.match(r'^.(\s*)\},?$', ln)
                    if m and stack and len(m.group(1)) == stack[-1][0]:
                        found.append(stack.pop())
                found += stack
                # keep only entries that are not just moved (same name on the other side)
                other = set(re.findall(r'(?m)^%s\s*"([^"]+)": \{' % re.escape("-" if sign == "+" else "+"), patch))
                found = [x for x in found if x[1] not in other]
                banks = [x[1] for x in found if x[1].startswith("event_") or x[1].endswith(".assets")]
                snd = [x for x in found if x[2].get("event") or x[2].get("path") and x[1] not in banks]
                if snd:
                    names = []
                    for _, n, a in snd:
                        extra = ", ".join(f"{k}={a[k]}" for k in ("event", "path", "time") if k in a)
                        names.append(f"{n} ({extra})" if extra else n)
                    hl.append(f"🔊 {len(snd)} {word} sound entr{'y' if len(snd) == 1 else 'ies'} in sound_studio.blkx: "
                              + "; ".join(names))
                if banks:
                    hl.append(f"🔊 {len(banks)} {word} sound bank(s): " + ", ".join(banks))
            continue
        olds, news = {}, {}
        for ln in patch.splitlines():
            m = _SND_KEY_RE.match(ln)
            if m:
                (olds if ln[0] == "-" else news).setdefault(m.group(2), []).append(m.group(3))
        for key, nv in news.items():
            ov = olds.get(key)
            if ov and ov != nv and key not in ("sound_pathStudio_unused",):
                if len(ov) == len(nv):
                    hl.append(f"🔊 Sound changed in {base}: " + "; ".join(dict.fromkeys(f"{key} {a} → {b}" for a, b in zip(ov, nv) if a != b)))
                else:
                    hl.append(f"🔊 Sound changed in {base}: {key} {', '.join(ov)} → {', '.join(nv)}")
    seen, res = set(), []
    for l in hl:
        if l not in seen:
            seen.add(l); res.append(l)
    return res


_UNIT_FILE_RE = re.compile(r"(?:^|/)gamedata/units/([a-z_]+)/(\w+)\.blkx$")
_NOT_VEHICLE_DIRS = {"humans", "infantry", "structures"}
_AI_ID_RE = re.compile(r"(?:^|_)ai_|_ai$")
_SCENERY_RE = re.compile(r"railway|(?:^|_)tram(?:_|$)|locomotive")
_UNUSUAL_RE = re.compile(r"(?:^|_)aero(?:_|$)|hovercraft|airship|zeppelin")


def unit_model_notes(files: list, new_v: dict) -> list:
    """Vehicle model files added to gamedata/units: playable-looking ones that are not in the shop
    yet (a new vehicle shows up here long before the shop), unusual chassis (aerowagons, hovercraft…),
    and AI / scenery models (coastal missiles, trains) on one short line."""
    ids = []
    for f in files:
        if f.get("status") != "added":
            continue
        m = _UNIT_FILE_RE.search(f["path"])
        if m and m.group(1) not in _NOT_VEHICLE_DIRS and m.group(2) not in ids:
            ids.append(m.group(2))
    ph = lambda e: "{{" + e + "}}"
    more = lambda lst, n: f" (+{len(lst) - n} more)" if len(lst) > n else ""
    unusual = [i for i in dict.fromkeys(ids + list(new_v)) if _UNUSUAL_RE.search(i)]   # also when the shop lists them
    ids = [i for i in ids if i not in new_v]
    scenery = [i for i in ids if i not in unusual and (_AI_ID_RE.search(i) or _SCENERY_RE.search(i))]
    playable = [i for i in ids if i not in unusual and i not in scenery]
    if not (unusual or scenery or playable):
        return []
    hl = []
    if unusual:
        hl.append("🚂 Unusual vehicle" + ("s" if len(unusual) > 1 else "") + " (aero / rail-car type chassis): "
                  + ", ".join(ph(i) for i in unusual))
    if playable:
        hl.append(f"🧩 {len(playable)} new vehicle model(s) in the files, not in the shop yet: "
                  + ", ".join(ph(i) for i in playable))
    if scenery:
        hl.append(f"🛰️ {len(scenery)} new AI / scenery model(s): "
                  + ", ".join(scenery))
    return hl


def preorder_notes(lang_items: list) -> list:
    """🛒 lines for pre-order packs spotted in the texts (regional_trophies.csv entitlements named
    …_preorder / "Pre-order - X Pack"), with the title / decal rewards that mention them, and a
    shorter line for the other new packs and bonuses."""
    pre_re = re.compile(r"pre-?order|предзаказ|précommande|preordine", re.I)
    packs, others, rewards = {}, [], {}
    for base, key, old, new in lang_items:
        if old or not new:
            continue
        m = re.match(r"^charServer/entitlement/(.+)$", key)
        if m and base == "regional_trophies.csv":
            if "preorder" in m.group(1) or pre_re.search(new):
                nm = re.sub(r"^\s*pre-?order\s*[-–:]\s*", "", new, flags=re.I)
                packs[m.group(1)] = re.sub(r"\s*Pack\s*$", "", nm).strip() or new
            else:
                others.append(new)
            continue
        m = re.match(r"^(title[\w/]*?)/desc$", key)
        if m and pre_re.search(new):
            pm = re.search(r"pre-?order\s*[-–:]\s*(.+?)\"?\s*Pack", new, re.I)
            if pm:
                rewards.setdefault(pm.group(1).strip().strip('"'), []).append(m.group(1))
    titles = {}
    for base, key, old, new in lang_items:
        if not old and new and key.startswith("title/"):
            titles[key[len("title/"):]] = new
    hl = []
    for ident, name in packs.items():
        line = f"🛒 PRE-ORDER pack: {name} ({ident})"
        rw = [titles.get(t.split("/")[0], t) for t in rewards.get(name, [])]
        if rw:
            line += " — reward title: " + ", ".join(rw)
        hl.append(line)
    if others:
        hl.append(f"🛒 {len(others)} new pack/bonus entitlement(s): " + ", ".join(others))
    return hl


def skin_unlock_notes(files: list) -> dict:
    """{vehicle id: [(skin, cost in GE)]} for the camouflages added to char/config/skins.blkx (cost 0 = free)."""
    out: dict = {}
    for f in files:
        if not f["path"].endswith("char.vromfs.bin_u/config/skins.blkx") or not f.get("patch"):
            continue
        cur = None
        for ln in f["patch"].splitlines():
            m = re.match(r'^\+\s*"([\w.\-]+)/([\w.\-]+)":\s*\{', ln)
            if m:
                cur = (m.group(1), m.group(2))
                out.setdefault(cur[0], []).append([cur[1], None])
                continue
            m = re.match(r'^\+\s*"costGold":\s*(-?\d+)', ln)
            if m and cur and out[cur[0]][-1][0] == cur[1]:
                out[cur[0]][-1][1] = int(m.group(1))
            elif not ln.startswith("+"):
                cur = None if ln[:1] == "-" or ln.startswith("@@") else cur
    return {k: [(a, b) for a, b in v] for k, v in out.items()}


def _parse_float_list(s: str) -> list | None:
    """Parse a comma-separated list of floats like '-10, 0, 1' -> [-10.0, 0.0, 1.0]. Returns None on failure."""
    try:
        return [float(x.strip()) for x in s.split(",")]
    except ValueError:
        return None


def _hl_vehicle_systems(out: dict, veh_skip: tuple) -> list:
    """Gearbox ratios, GNSS launching, visual detection and chaff highlights from the detail notes."""
    hl: list = []
    # Gearbox ratios: the top speed follows them (a lower forward ratio = faster, a lower reverse ratio = slower)
    gears: dict = {}
    for subj, notes in out.items():
        if subj.startswith(veh_skip) or subj.startswith("__"):
            continue
        for n_ in notes:
            m_ = re.match(r"^ratio: \[([-\d.,\s]+)\] → \[([-\d.,\s]+)\]$", n_)
            if not m_:
                continue
            a_ = _parse_float_list(m_.group(1))
            b_ = _parse_float_list(m_.group(2))
            if a_ is None or b_ is None:
                continue
            # Expected structure: [reverse, neutral, ..., forward] with reverse < 0, neutral = 0, forward > 0
            if len(a_) >= 3 and len(b_) >= 3 and a_[0] < 0 and b_[0] < 0 and a_[1] == 0 == b_[1] and a_[-1] > 0 and b_[-1] > 0:
                fwd = (a_[-1] / b_[-1] - 1) * 100
                rev = (a_[0] / b_[0] - 1) * 100
                if abs(fwd) >= 0.5 or abs(rev) >= 0.5:
                    gears.setdefault(f"forward ≈ {fwd:+.1f}%, reverse ≈ {rev:+.1f}%", []).extend(
                        x.strip("▄◄ ") for x in subj.split(", "))
            break
    if gears:
        hl.append("🚙 Max speed changed (gear ratios): " + "; ".join(
            f"{', '.join(list(dict.fromkeys(v))[:6])} — {k}" for k, v in gears.items()))
    # GNSS launching switched off / on for missiles
    gnss: dict = {"disabled": [], "enabled": []}
    for subj, notes in out.items():
        if not subj.startswith("Weapon: "):
            continue
        for n_ in notes:
            m_ = re.match(r"^(?:added gnss: (true|false)|gnss: (?:true|false) → (true|false))\b", n_)
            if m_:
                val_ = m_.group(1) or m_.group(2)
                gnss["enabled" if val_ == "true" else "disabled"].extend(re.sub(r"^Weapon: ", "", x.strip()) for x in subj.split(", "))
    for what_, names_ in gnss.items():
        if names_:
            hl.append(f"🛰️ GNSS launching {what_}: {_hl_wnames(names_)}")
    # Visual detection (how far targets are seen): base range, range per metre of size, below-horizon multiplier
    vis, below = [], {"old": [], "new": []}
    for n_ in out.get("Game parameters (gameparams.blkx)", []):
        m_ = re.match(r"^visualDetectDistanceFor0mBboxDiagTarget: ([\d.]+) → ([\d.]+)(?: \(([^)]+)\))?", n_)
        if m_:
            vis.append(f"base range for a 0 m target {m_.group(1)} → {m_.group(2)} m" + (f" ({m_.group(3)})" if m_.group(3) else ""))
        m_ = re.match(r"^visualDetectDistanceCoefficientFor1mBboxDiagTarget: ([\d.]+) → ([\d.]+)(?: \(([^)]+)\))?", n_)
        if m_:
            vis.append(f"range per metre of target size {m_.group(1)} → {m_.group(2)} m" + (f" ({m_.group(3)})" if m_.group(3) else ""))
        m_ = re.match(r"^belowHorizonDetectionMultiplier: \[[^,\]]+, ([\d.]+)\] → \[[^,\]]+, ([\d.]+)\]", n_)
        if m_:
            below["old"].append(m_.group(1))
            below["new"].append(m_.group(2))
    if below["old"]:
        olds_, news_ = list(dict.fromkeys(below["old"])), list(dict.fromkeys(below["new"]))
        vis.append(f"below-horizon multiplier {' / '.join(olds_)} → {' / '.join(news_)}")
    if vis:
        hl.append("👁️ Visual detection changed: " + ", ".join(vis))
    # Chaff added to / removed from the countermeasure launchers of a vehicle
    chaff: dict = {"added": [], "removed": []}
    for subj, notes in out.items():
        if subj.startswith(veh_skip) or subj.startswith("__"):
            continue
        for n_ in notes:
            m_ = re.match(r"^blk: \S*countermeasure\S*?(_with_chaff)?\.blk → \S*countermeasure\S*?(_with_chaff)?\.blk$", n_)
            if m_ and bool(m_.group(1)) != bool(m_.group(2)):
                chaff["added" if m_.group(2) else "removed"].extend(x.strip("▄◄ ") for x in subj.split(", "))
    for what_, names_ in chaff.items():
        if names_:
            hl.append(f"🛡️ Chaff {'added to' if what_ == 'added' else 'removed from'} the countermeasure launchers of "
                      + ", ".join(list(dict.fromkeys(names_))[:8]))
    return hl


def _hl_sensors_techtree(out: dict) -> list:
    """Sensor changes and tech tree highlights from the detail notes."""
    hl: list = []
    sens_n, sens_ids, band_n = 0, [], 0
    for subj, notes in out.items():
        names = [x for x in subj.split(", ") if x.startswith("Sensor: ")]
        mc = re.match(r"^(\d+) sensors with the same change", subj)
        if not (names or mc):
            continue
        n_s = len(names) or int(mc.group(1))
        lists = [n_ for n_ in notes if re.match(r"^added \d+ list entr(y|ies): ", n_)]
        if lists:
            sens_n += n_s
            for n_ in lists:
                sens_ids += [x for x in n_.split(": ", 1)[1].split("; ") if x not in sens_ids]
        if any(re.match(r"^added band\d+: true", n_) for n_ in notes):
            band_n += n_s
    chg: dict = {}                                           # sensors whose parameters changed, same change grouped
    for subj, notes in out.items():
        names = [x.replace("Sensor: ", "") for x in subj.split(", ") if x.startswith("Sensor: ")]
        if re.match(r"^\d+ sensors", subj):                      # "29 sensors with the same change": the list is in a note
            names = [x.replace("Sensor: ", "") for n_ in notes if n_.startswith("applies to: ")
                     for x in n_.split(": ", 1)[1].split(", ")]
        if not names or (len(names) > 12 and not re.match(r"^\d+ sensors", subj)):
            continue
        for n_ in notes:
            if re.match(r"^(elevation\w*|azimuth\w*|range\w*|matchSector|limits?\w*|\w*Range)\b", n_) and "→" in n_ \
                    and not n_.startswith("added "):
                chg.setdefault(n_[:70], []).extend(names)
    if chg:
        hl.append("📡 Sensors changed: " + "; ".join(
            (f"{len(set(v))} sensors ({', '.join(list(dict.fromkeys(v))[:3])}, +{len(set(v)) - 3})" if len(set(v)) > 5
             else ", ".join(list(dict.fromkeys(v))[:4])) + f": {k}" for k, v in list(chg.items())[:6]))
    if sens_n or band_n:
        bits = []
        if sens_n:
            bits.append(f"{sens_n} sensors list {', '.join(dict.fromkeys(sens_ids[:4]))} in their detection lists")
        if band_n:
            bits.append(f"a band enabled on {band_n} sensors")
        hl.append("📡 Sensors: " + "; ".join(bits))
    reqs = out.get("Tech tree requirements", [])
    if reqs:
        shown = "; ".join(reqs[:10]) + (f" (+{len(reqs) - 10})" if len(reqs) > 10 else "")
        hl.append("🌳 Tech tree requirements (vehicles to buy before the next tier unlocks): " + shown)
    # Tech tree: tier moves ("rank: 3 → 5"), same move grouped
    tiers: dict = {}
    for subj, notes in out.items():
        for n in notes:
            m = re.match(r"^rank: (\d+) → (\d+)$", n)
            if m:
                tiers.setdefault((int(m.group(1)), int(m.group(2))), []).append(subj)
    for (a, b), subs in tiers.items():
        hl.append(f"🌳 Tech tree: {', '.join(dict.fromkeys(subs))}: tier {ROMAN.get(a, a)} → {ROMAN.get(b, b)}")
    return hl


def _hl_loadouts(out: dict) -> list:
    """Loadout changes and new/removed loadouts/weapons highlights from the detail notes."""
    hl: list = []
    lo: dict = {}
    for subj, notes in out.items():
        for n in notes:
            if n.startswith("loadout changes — "):
                segs = [x for x in n[len("loadout changes — "):].split("; ") if x.startswith("loadout")]
                m = re.match(r"^loadouts?: (.*?)(?: \(\+(\d+)\))?$", segs[0]) if segs else None
                cnt = len(m.group(1).split(", ")) + int(m.group(2) or 0) if m else 0
                key = f"{cnt} loadout{'s' if cnt != 1 else ''} changed" if cnt else "weapons / pylons changed"
                lo.setdefault(key, []).extend(x.strip("▄◄ ") for x in subj.split(", "))
    if lo:
        items = [f"{', '.join(list(dict.fromkeys(v))[:6])}: {k}" for k, v in list(lo.items())[:6]]
        hl.append("🧰 Loadout changes: " + "; ".join(items) + (f" (+{len(lo) - 6} more)" if len(lo) > 6 else ""))
    # New / removed loadouts (weapon presets) and new weapons
    for pre, label in (("Weapon preset: ", "loadout"), ("Weapon: ", "weapon")):
        for verb, mark in (("added file", "New"), ("removed file", "Removed")):
            ids = []
            for subj, notes in out.items():
                if subj.startswith(pre) and any(n.startswith(verb) for n in notes):
                    ids += [re.sub(r"^" + pre, "", x.strip()) for x in subj.split(", ")]
            if ids:
                ids = [i for i in dict.fromkeys(ids) if "adapter" not in i]
                irm = [i for i in ids if i.startswith("ir_reduce_multipliers")]
                if irm and label == "weapon":
                    hl.append(f"🛩️ IR brightness multipliers {'added' if mark == 'New' else 'removed'} for {len(irm)} helicopters / aircraft")
                    ids = [i for i in ids if i not in irm]
                if not ids:
                    continue
                shown = ", ".join(("{{w:%s}}" % i) if label == "weapon" else i for i in ids[:10])
                hl.append(f"🧰 {mark} {label}{'s' if len(ids) > 1 else ''}: {shown}" + (f" (+{len(ids) - 10})" if len(ids) > 10 else ""))
    return hl


def _hl_missions(out: dict) -> list:
    """Mission-related highlights from the detail notes."""
    hl: list = []
    mis: dict = {}
    for n_ in out.get("Missions", []):
        name, sep, rest = n_.partition(": ")
        if sep:
            mis.setdefault(name, []).append(rest)
    peri = [k for k, v in mis.items() for r in v if '"spawnAtPeriscopeDepth": true' in r and r.startswith("+")]
    peri = [x for k in peri for x in k.split(", ")]
    if peri:
        hl.append("🎯 Submarines spawn at periscope depth: " + ", ".join(
            re.sub(r"_(battle|nbttl|nconq)$", "", x).replace("_", " ").title() for x in dict.fromkeys(peri)))
    sub_sw = [x for k, v in mis.items() for r in v if '- "is_subs_play"' in r for x in k.split(", ")]
    sub_sw += [k for k, v in mis.items() if any(r.startswith("removed switch is_subs_play") for r in v)]
    if sub_sw:
        hl.append("🎯 Submarine switch (is_subs_play) removed from the missions: " + ", ".join(
            re.sub(r"_n2m$", "", x).replace("_", " ").title() for x in dict.fromkeys(sub_sw)))
    for k, v in mis.items():
        rem = [r for r in v if r.startswith("removed target")]
        oth = [r for r in v if r.startswith("added ") and "→" not in r][:3]
        if len(rem) >= 2 or (rem and oth):
            hl.append(f"🎯 {k.replace('_', ' ').title()}: {len(rem)} targets removed" + (f"; {'; '.join(oth)}" if oth else ""))
    areas: dict = {}                                         # capture / spawn areas renamed (and moved) in a mission
    for k, v in mis.items():
        kinds = [re.sub(r"^area_|\d+$", "", m.group(1)).strip("_").replace("_", " ") for r in v
                 for m in [re.match(r"^\{\{(area_\w+)\}\} → \{\{(area_\w+)\}\}$", r)] if m]
        if len(kinds) >= 3:
            a = areas.setdefault(k.replace("_mirror", ""), [0, set()])
            a[0] = max(a[0], len(kinds))
            a[1].update(kinds)
    for k, (n_a, kinds) in areas.items():
        title = re.sub(r"^air_", "", k).replace("_", " ").title().replace(" Tdm", " TDM")
        hl.append(f"🎯 Mission areas: {title}: {n_a} areas renamed / repositioned ({', '.join(sorted(kinds))})")
    sub_sp = [(m.group(1), m.group(2)) for r in (out.get("Missions") or [])
              for m in [re.match(r"^(\w+): submarine spawns removed \((\d+) spawn blocks\)", r)] if m]
    if sub_sp:
        hl.append("🎯 Submarine spawns removed from: " + ", ".join(k.replace("_", " ").title() for k, _ in sub_sp))
    for r in (out.get("Missions") or []):
        m_ = re.match(r"^(\w+): added (\d+) list entries: t1_player(\d+) … t2_player(\d+)", r)
        if m_:
            hl.append(f"🎯 {m_.group(1).replace('_', ' ').title()}: player slots raised to {m_.group(4)} per team")
    if any(n_.startswith("added nuclear_sound_alarm") for k_, v_ in out.items() if k_.startswith("Entity templates: nuclear") for n_ in v_):
        hl.append("🎯 Nuclear Escalation: nuclear alarm sound added")
    airf = [m.group(1) for r in (out.get("Missions") or []) for m in [re.match(r"^(\w+): .*— airfields$", r)] if m]
    if len(airf) >= 5:
        hl.append(f"🎯 Airfield settings edited on {len(airf)} maps")
    return hl


def _hl_weapons_rebalanced(out: dict) -> list:
    """Weapons whose behaviour changed, grouped by identical change."""
    hl: list = []
    wkey = re.compile(r"^(lockMode|rangeBand\d|rangeMax|rangeMin|launchAngleMax|timeToGain\d|timeTableCorrection|"
                      r"time|timeFire|speed|mass|maxDistance|reloadTime|bulletCount|dragCx|endSpeed|minDist|recoilMultiplier|shotFreq|gateWidth)\b")
    wgroups: dict = {}
    for subj, notes in out.items():
        if not subj.startswith("Weapon: "):
            continue
        keep = [n for n in notes if wkey.match(n.split(" ", 1)[0].rstrip(":")) or wkey.match(n.split(" ", 2)[1] if n.startswith("added ") else "")]
        keep += [f"reworked ({m.group(1)} lines)" for n in notes for m in [re.match(r"^large change: (\+\d+/−\d+) lines", n)] if m]
        keep = [n for n in keep if not n.startswith(("added backGroundFactor",))]
        tab = [n for n in keep if re.match(r"^(added )?(rangeMin|rangeMax|timeMax)\b", n) and re.search(r"\[[^\]]*,[^\]]*,[^\]]*,", n)]
        if len(tab) >= 2:                                    # arrays of numbers say nothing: one word instead
            keep = [n for n in keep if n not in tab] + ["range tables reworked"]
        keep = keep[:4]
        if keep:
            wgroups.setdefault("; ".join(keep), []).extend(re.sub(r"^Weapon: ", "", x.strip()) for x in subj.split(", "))
    if wgroups:
        items = [f"{_hl_wnames(names)}: {changes}" for changes, names in wgroups.items()]
        hl.append("🚀 Weapons rebalanced: " + "; ".join(items[:12]))
    return hl


def _hl_modifications(out: dict) -> list:
    """Modification tree changes per vehicle (removed / added / reworked)."""
    hl: list = []
    mod_groups: dict = {}
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Damage", "Game", "Entity", "Template", "Mission")) or subj.startswith("__"):
            continue
        rem, add = {}, {}
        for n in notes:
            m = re.match(r"^(removed|added) (\w+):.*(?:tier|prevModification|reqModification|modClass).*$", n)
            if m and not m.group(2) in ("node", "preset", "emitter"):
                (rem if m.group(1) == "removed" else add)[m.group(2)] = n
        if not (rem or add):
            continue
        reworked = [k for k in rem if k in add]
        gone = [k for k in rem if k not in add]
        new = [k for k in add if k not in rem]
        bits = []
        if gone:
            bits.append("removed: " + ", ".join("{{m:" + k + "}}" for k in gone[:8]))
        if new:
            bits.append("added: " + ", ".join("{{m:" + k + "}}" for k in new[:8]))
        if reworked:
            bits.append("requirements changed: " + ", ".join("{{m:" + k + "}}" for k in reworked[:8]))
        if len(rem) + len(add) >= 2 or new:
            mod_groups.setdefault("; ".join(bits), []).append(subj.lstrip("▄◄► "))
    for bits_txt, subjects in mod_groups.items():
        hl.append(f"🔧 {', '.join(subjects)}: modifications — {bits_txt}")
    return hl


def _hl_skins(files: list, ph) -> list:
    """New camouflages / skins highlights."""
    hl: list = []
    all_skins = skin_unlock_notes(files)
    if len(all_skins) >= 6:                                  # a skin pack for many vehicles: one line per price
        by_tail: dict = {}
        fam: dict = {}                                       # same aircraft under several nations (us_f_35a, uk_f_35a…)
        for unit, skins in all_skins.items():
            stem = unit.rsplit("_", 1)[0] if unit.count("_") >= 2 else unit
            fam.setdefault(stem if re.search(r"\d", stem) else unit, []).append(unit)
        merged = {}
        for units_ in fam.values():
            allsk = [x for u in units_ for x in all_skins[u]]
            merged[units_[0]] = (allsk, len(units_))
        for unit, (skins, nvar) in merged.items():
            costs = {c for _, c in skins if c is not None}
            c0 = next(iter(costs)) if len(costs) == 1 else None
            tail = ("" if c0 is None and costs else " — free" if c0 == 0 else " — not sold for GE" if c0 is not None and c0 < 0
                    else f" — {c0} GE each" if c0 else "")
            by_tail.setdefault(tail, []).append(f"{ph(unit)} ×{len(skins)}" + (f" ({nvar} variants)" if nvar > 1 else ""))
        for tail, units in by_tail.items():
            hl.append(f"🎨 New camouflages for {len(units)} vehicle{'s' if len(units) > 1 else ''}: " + ", ".join(units) + tail)
        all_skins = {}
    for unit, skins in all_skins.items():
        costs = {c for _, c in skins if c is not None}
        if len(costs) == 1:                                  # one price for all: say it once
            c0 = next(iter(costs))
            names = ", ".join(sk for sk, _ in skins)
            tail = " — free" if c0 == 0 else " — not sold for GE" if c0 < 0 else f" — {c0} GE each"
        else:
            names, tail = ", ".join(sk if c is None else f"{sk} ({c} GE)" for sk, c in skins), ""
        hl.append(f"🎨 {len(skins)} new camouflage{'s' if len(skins) > 1 else ''} for {ph(unit)}: {names}{tail}")
    return hl


def _hl_sounds(files: list, sound_lines: list | None) -> list:
    """Sound change highlights, grouped by identical change per file."""
    hl: list = []
    snd = list(sound_lines if sound_lines is not None else sound_notes(files))
    per_file: dict = {}
    rest = []
    for l_ in snd:
        m_ = re.match(r"^🔊 Sound changed in (\S+): (.*)$", l_)
        if m_:
            per_file.setdefault(m_.group(1), []).append(m_.group(2))
        else:
            rest.append(l_)
    same: dict = {}
    for f_, chg_ in per_file.items():
        same.setdefault("; ".join(dict.fromkeys(chg_)), []).append(f_)
    for chg_, fl in same.items():
        names_ = ", ".join(x.replace(".blkx", "") for x in fl[:6]) + (f" (+{len(fl) - 6})" if len(fl) > 6 else "")
        hl.append(f"🔊 Sound changed in {names_}: " + chg_[:300])
    hl.extend(rest)
    return hl


def _hl_br_changes(br_rep: dict, new_v: dict, ph) -> list:
    """BR mode changes and BR penalties highlights."""
    hl: list = []
    by_ent: dict = {}
    for label, items in (br_rep.get("modes") or {}).items():
        for e, o, n in items:
            if e not in new_v:
                by_ent.setdefault(e, []).append(f"{label} {o} → {n}")
    br_groups: dict = {}                                     # vehicles with the same BR change share one line
    for e, vals in by_ent.items():
        br_groups.setdefault(", ".join(vals), []).append(ph(e))
    for vals, ents in br_groups.items():
        hl.append("📈 " + ", ".join(ents) + ": " + vals)
    if br_rep.get("penalties"):
        pen: dict = {}
        for e, lst in br_rep["penalties"].items():
            for mod, o, n in lst:
                txt = (f"+{n / 3:.1f}" if o is None else f"removed (was +{o / 3:.1f})" if n is None
                       else f"+{o / 3:.1f} → +{n / 3:.1f}")
                pen.setdefault(("{{m:" + mod + "}}", txt), []).append(ph(e))
        hl.append("📈 BR penalties: " + "; ".join(f"{m} {t} ({', '.join(dict.fromkeys(v))})" for (m, t), v in pen.items()))
    return hl


def _hl_events_unlocks(lang_items: list, events: dict, unlock_ids: dict, ph) -> list:
    """Event and unlock highlights (decals, titles, medals, profile frames, trophies)."""
    hl: list = []
    ev_txt = [n for base, key, o, n in lang_items
              if base == "special_events.csv" and o is None and n and not _HL_DESC_RE.search(key)]
    for ev, ids in events.items():
        hl.append(f"🎉 Event {ev}: " + ", ".join(ph(e) for e in ids))
    if ev_txt:
        ev_txt = list(dict.fromkeys(ev_txt))
        hl.append("🎉 New event text: " + ", ".join(f"“{_one_line(t, 400)}”" for t in ev_txt))

    named: dict = {}
    for base, key, o, n in lang_items:
        if base.startswith("unlocks_") and o is None and n and not _HL_DESC_RE.search(key):
            named.setdefault(base[len("unlocks_"):-len(".csv")], []).append(n)
    for sub, names_ in named.items():
        if sub not in _HL_LANG:
            continue
        icon, label = _HL_LANG[sub]
        names_ = list(dict.fromkeys(names_))
        hl.append(f"{icon} New {label}{'s' if len(names_) > 1 else ''}: "
                  + ", ".join(f"“{_one_line(t, 400)}”" for t in names_))
    by_type: dict = {}
    for ident, typ in unlock_ids.items():
        if typ in _HL_UNLOCK_TYPE and _HL_UNLOCK_TYPE[typ] not in named:     # no readable name found: show the ids
            by_type.setdefault(typ, []).append(ident)
    for typ, ids in by_type.items():
        hl.append(f"{_HL_LANG[_HL_UNLOCK_TYPE[typ]][0]} {len(ids)} new {typ} unlock(s): " + ", ".join(ids))
    return hl


def _hl_images(files: list, ph, img_out: list | None) -> tuple:
    """Image highlights (profile frames, decals, vehicle art). Returns (hl_lines, art_dict)."""
    hl: list = []
    added = [f["path"] for f in files if f.get("status") == "added" and _IMG_EXT_RE.search(f["path"])]
    frames = [re.sub(r"^frame_", "", Path(p).stem) for p in added if "/avatar_frames/" in p]
    decal_imgs = [p for p in added if re.search(r"/decals?/", p)]
    art: dict = {}
    for p_ in added:
        m = (re.search(r"/gameuiskin/([\w]+?)_ico\.svg$", p_) or re.search(r"(?:^|/)atlases\.vromfs\.bin_u/units/([\w]+)\.png$", p_)
             or re.search(r"(?:^|/)tex\.vromfs\.bin_u/(?:tanks|aircrafts|helicopters|ships|boats)/([\w]+)\.png$", p_))
        if m and not m.group(1).startswith(("frame_", "cardicon_")):
            art.setdefault(m.group(1), []).append(p_)
    upd: dict = {}                                           # art that was replaced (same file, new picture)
    for f in files:
        if f.get("status") == "modified" and _IMG_EXT_RE.search(f["path"]):
            m = (re.search(r"(?:^|/)atlases\.vromfs\.bin_u/units/([\w]+)\.png$", f["path"])
                 or re.search(r"(?:^|/)tex\.vromfs\.bin_u/(?:tanks|aircrafts|helicopters|ships|boats)/([\w]+)\.png$", f["path"]))
            if m:
                upd.setdefault(m.group(1), []).append(f["path"])
    img_items = []                                           # all the images in ONE highlight card
    if frames:
        seq: dict = {}
        for fr in frames:                                    # collapse numbered animation frames
            m = re.match(r"^(.*?)_?(\d+)$", fr)
            seq.setdefault(m.group(1) if m else fr, []).append(m.group(2) if m else None)
        parts = []
        for base, nums in seq.items():
            if nums[0] is None or len(nums) == 1:
                parts.append(base if nums[0] is None else f"{base}_{nums[0]}")
            else:
                parts.append(f"{base} ({len(nums)} frames {min(nums)}–{max(nums)})")
        img_items.append("profile frames: " + ", ".join(parts))
    if decal_imgs:
        img_items.append(f"decals: {len(decal_imgs)} new image(s)")
    if art:
        by_n: dict = {}
        for ent, ps in art.items():
            by_n.setdefault(len(ps), []).append(ph(ent))
        for n_, names_ in sorted(by_n.items(), key=lambda kv: -len(kv[1])):
            img_items.append(f"vehicle art ({n_} file{'s' if n_ > 1 else ''} each: icon / tech tree / statcard): "
                             + ", ".join(names_))
    if upd:
        img_items.append("updated vehicle art (tech tree / statcard): " + ", ".join(ph(e) for e in upd))
    if len(img_items) == 1:                                  # a single kind: its name is the title (", " list)
        lab, _, body = img_items[0].partition(": ")
        hl.append(f"🖼️ New {lab}: {body}")
    elif img_items:
        hl.append("🖼️ New images: " + "; ".join(img_items))
    if img_out is not None:                  # the pictures worth showing next to the highlights: "label|path"
        shown = re.compile(r"\.(png|jpe?g|webp|gif)$", re.I)
        for ent, ps in art.items():
            for p_ in sorted((x for x in ps if shown.search(x)), key=lambda x: (not x.startswith("tex.vromfs"), x)):
                img_out.append(f"{ph(ent)} · {'statcard' if p_.startswith('tex.vromfs') else 'tech tree'}|{p_}")
        for p_ in added:
            if shown.search(p_) and "/avatar_frames/" in p_:
                img_out.append(f"frame {re.sub(r'^frame_', '', Path(p_).stem)}|{p_}")
        for p_ in decal_imgs:
            if shown.search(p_):
                img_out.append(f"decal {Path(p_).stem}|{p_}")
    return hl, art


def _hl_economy(out: dict) -> list:
    """Economy summary: how many vehicles changed and which way prices moved."""
    hl: list = []
    trend: dict = {}
    big: list = []
    n_econ = 0
    for subj, notes in out.items():
        for n in notes:
            if n.startswith("economy: "):
                n_econ += 1
                for part in n[9:].split(", "):
                    m = re.match(r"^(.*?) (-?[\d.]+) → (-?[\d.]+)$", part)
                    if m and float(m.group(2)):
                        a, b = float(m.group(2)), float(m.group(3))
                        trend.setdefault(m.group(1), []).append((b - a) / a * 100)
                        if m.group(1) in ("research cost (RP)", "purchase cost (SL)"):
                            big.append((abs(b - a) / a, subj.strip("▄◄ "), m.group(1), m.group(2), m.group(3), (b - a) / a * 100))
    if n_econ:
        bits = []
        for lab, ch in trend.items():
            up, down = sum(c > 0 for c in ch), sum(c < 0 for c in ch)
            bits.append(f"{lab}: {up}↑ {down}↓ (avg {sum(ch) / len(ch):+.1f}%)")
        top = "; ".join(f"{sj}: {lab} {a} → {b} ({pc:+.0f}%)" for _, sj, lab, a, b, pc in sorted(big, reverse=True)[:3])
        hl.append(f"💰 Economy: {n_econ} vehicle{'s' if n_econ > 1 else ''} changed — " + "; ".join(bits[:6]) + (f" — biggest: {top}" if top else ""))
    return hl


def _hl_vehicle_features(out: dict, new_v: dict, new_names: set | None, veh_skip: tuple) -> list:
    """Aircraft features, reworked vehicles, anti-air targeting, flight model, active protection, naval."""
    hl: list = []
    feat: dict = {}
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Missions")) or subj.startswith("__"):
            continue
        bits = []
        bays = [n for n in notes if re.match(r"^removed hasAutomaticBayDoor\d", n)]
        if bays:
            bits.append("automatic bay doors removed")
        for n in notes:
            m = re.match(r"^has(\w+): (true|false) → (true|false)$", n)
            if m and not m.group(1).startswith("AutomaticBayDoor"):
                what = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(1)).lower()
                bits.append(f"{what} {'enabled' if m.group(3) == 'true' else 'disabled'}")
        if bits:
            feat.setdefault("; ".join(bits), []).extend(x.strip("▄◄ ") for x in subj.split(", "))
    if feat:
        hl.append("🛩️ Aircraft features: " + "; ".join(f"{', '.join(dict.fromkeys(v))}: {k}" for k, v in list(feat.items())[:6]))
    # Vehicles with a heavy rework: which parts changed
    parts_re = (("damage model", r"(armorThickness|armorClass|_dm\b|dmPart|\bhp \d)"),
                ("optics / sensors", r"(resolution|zoom|\bfov|distRange|velRange|altRange|sensor)"),
                ("chassis / transmission", r"(momentOfInertia|CenterOfGravity|suspension|^ratio|dampening)"),
                ("weapons / loadouts", r"^loadout changes"))
    rew = []
    for subj, notes in out.items():
        if len(notes) < 30 or subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Missions", "Hangar")) or subj.startswith("__"):
            continue
        if re.sub(r"[{}▄◄ ]", "", subj) in new_v or subj.strip("▄◄ ") in (new_names or ()):   # a new vehicle is not a "rework"
            continue
        cats = [lab for lab, rx in parts_re if sum(bool(re.search(rx, n)) for n in notes) >= 6]
        if not cats and sum(bool(re.search(r"\d+ blocks|_dm\b", n)) for n in notes) >= 10:
            cats = ["damage model / armour"]
        if len(cats) >= 2 or (cats and len(notes) >= 60) or (cats == ["damage model"] and sum(bool(re.search(r"\d+ blocks|_dm\b", n)) for n in notes) >= 20) \
                or cats == ["damage model / armour"]:        # a single area is enough when the list is long
            rew.append(f"{subj.strip('▄◄ ')} — {', '.join(cats)}")
    big: list = []                                           # vehicles whose file was too big for the API diff
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar")) or subj.startswith("__"):
            continue
        if not any(n_.startswith("heavily reworked") for n_ in notes) or subj.strip("▄◄ ") in (new_names or ()):
            continue
        ap = next((n_.split(": ", 1)[1].split(", ") for n_ in notes if n_.startswith("applies to: ")), None)
        names_ = ap or [x.strip("▄◄ ") for x in subj.split(", ")]
        big += [x for x in names_ if x not in big and not re.match(r"^\d+ vehicles", x)]
    if big and not rew:
        rew.append(f"{', '.join(big[:8])}{f' (+{len(big) - 8})' if len(big) > 8 else ''} — model / armour data reworked")
    if rew:
        hl.append("🛠 Reworked vehicles: " + "; ".join(rew[:8]))
    # Ground vehicles that can now shoot at aircraft (accuracyAir / targetPriority added)
    n_aa = 0
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar")) or subj.startswith("__"):
            continue
        if any(re.match(r"^(accuracyAir: 0 → [1-9]|added targetPriority\b)", n_) for n_ in notes):
            m_ = re.match(r"^(\d+) vehicles", subj)
            n_aa += int(m_.group(1)) if m_ else len([x for x in subj.split(", ") if x.strip()])
    if n_aa >= 5:
        hl.append(f"🎯 Anti-air targeting added to the guns of {n_aa} ground vehicles / units")
    # Flight model: wing geometry, drag / lift coefficients, fuel tanks
    fm_cats = (("wing geometry", r"^(wingspan|SweptAngle|(Left|Right)(Mid|Out|In)\b|Arm\b|WingArea)"),
               ("aerodynamic centre (Mach)", r"^(MachMax\d+|MultMachMax\d+)"),
               ("drag / lift", r"^(Oswalds\w*|ClTo\w*|Cl\d|ClMax\w*|CdMin\w*|Cx\w*)"),
               ("fuel tanks", r"^(tank\d+_(capacity|priority)|SeparateFuelTanks)"))
    fm: dict = {}
    for subj, notes in out.items():
        if subj.startswith(veh_skip) or subj.startswith("__"):
            continue
        em = [m_ for n_ in notes for m_ in [re.match(r"^empty mass: (\d+) → (\d+)", n_)] if m_]
        if em:
            fm.setdefault(f"empty mass {em[0].group(1)} → {em[0].group(2)} kg", []).extend(x.strip("▄◄ ") for x in subj.split(", "))
        eng = [n_ for n_ in notes if re.match(r"^(manifold pressure|RPM\d*)\b.*→", n_)]
        if eng and len(subj) < 40:
            fm.setdefault("engine power / RPM", []).extend(x.strip("▄◄ ") for x in subj.split(", "))
        cats = [lab for lab, rx in fm_cats if sum(bool(re.search(rx, n)) for n in notes) >= 2]
        if cats:
            fm.setdefault(", ".join(cats), []).extend(x.strip("▄◄ ") for x in subj.split(", "))
    if fm:
        hl.append("✈️ Flight model: " + "; ".join(f"{', '.join(dict.fromkeys(v))}: {k}" for k, v in fm.items()))
    # Active protection systems and naval equipment added to vehicles
    aps: dict = {}
    nav: dict = {}
    for subj, notes in out.items():
        if subj.startswith(veh_skip) or subj.startswith("__"):
            continue
        for n in notes:
            m = re.match(r"^added ActiveProtectionSystem: .*?\bmodel (\w+)", n)
            if m:
                aps.setdefault(m.group(1).title(), []).extend(x.strip("▄◄ ") for x in subj.split(", "))
            for rx, lab in ((r"^added smokeScreen settings", "smoke screen added"), (r"^added shipDamageControl", "damage control added")):
                if re.match(rx, n):
                    nav.setdefault(lab, []).extend(x.strip("▄◄ ") for x in subj.split(", "))
    if aps:
        hl.append("🛡️ Active protection added: " + "; ".join(f"{', '.join(dict.fromkeys(v))} ({k})" for k, v in aps.items()))
    if nav:
        hl.append("🚢 Naval features: " + "; ".join(f"{', '.join(dict.fromkeys(v))}: {k}" for k, v in nav.items()))
    return hl


def _hl_misc_features(out: dict) -> list:
    """Misc vehicle/weapon features: BR no longer hidden, night vision, FPV, launcher speed, spall liners, radar designation."""
    hl: list = []
    unhid, nv, fpv = [], [], []
    for subj, notes in out.items():
        if subj.startswith("__"):
            continue
        names_ = [re.sub(r"^[^\w{(]+", "", x) for x in subj.split(", ")]
        if any(n_ == "BR is no longer hidden" for n_ in notes):
            unhid += names_
        if subj.startswith("Weapon") and any(re.match(r"^hasNightVision: false → true", n_) for n_ in notes):
            nv += [x.replace("Weapon: ", "") for x in names_]
        if any(n_.startswith("added fpvShellThermal") for n_ in notes):
            ap = next((n_.split(": ", 1)[1].split(", ") for n_ in notes if n_.startswith("applies to: ")), None)
            fpv += [re.sub(r"^[^\w{(]+", "", x) for x in (ap or names_)]
    if unhid:
        hl.append("📈 BR no longer hidden: " + ", ".join(dict.fromkeys(unhid)))
    if nv:
        hl.append("🎯 Night vision enabled in FPV mode: " + ", ".join("{{w:%s}}" % x for x in dict.fromkeys(nv)))
    if fpv:
        hl.append(f"🛩️ FPV missile thermal camera added to {len(set(fpv))} aircraft: " + ", ".join(list(dict.fromkeys(fpv))[:8]))
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Entity", "Game", "Level", "Template", "Missions")) or subj.startswith("__"):
            continue
        for n_ in notes:
            m_ = re.match(r"^battlePositionSpeed: ([\d.]+) → ([\d.]+)", n_)
            if m_:
                hl.append(f"🚀 {subj.strip('▄◄► ')}: max speed with the launcher unfolded {m_.group(1)} → {m_.group(2)} km/h")
        liners = [n_ for n_ in notes if re.match(r"^added spall_liner_\d+_dm", n_)]
        if len(liners) >= 3:
            hl.append(f"🛡️ {subj.strip('▄◄► ')}: {len(liners)} spall liners added")
    n_des = 0
    for subj, notes in out.items():
        if any(re.match(r"^added (\d+ blocks )?setDesignationSourceType", n_) for n_ in notes):
            ap = next((n_.split(": ", 1)[1].split(", ") for n_ in notes if n_.startswith("applies to: ")), None)
            n_des += len(ap) if ap else len([x for x in subj.split(", ") if x.startswith("Sensor: ")]) or 1
    if n_des >= 3:
        hl.append(f"📡 Radar designation source type set on {n_des} sensors")
    return hl


def _hl_cosmetics(out: dict, hl: list, ev_titles: list) -> list:
    """Cosmetic highlights: profile background, camouflage, titles, decals, hidden vehicles, mission files, popups, banners, mission changes."""
    new_hl: list = []
    if out.get("New profile header texts"):
        new_hl.append("🎨 New profile background: " + ", ".join(x.strip('"“” ') for x in out["New profile header texts"][:4]))
    camo: dict = {}                                          # skins whose camouflage type (forest / desert / urban…) changed
    for k_, v_ in out.items():
        if "skinslocations" not in k_:
            continue
        for n_ in v_:
            m_ = re.match(r"^(?:added )?(\w+?)/(\w+): camoType (?:\w+ → )?(\w+)", n_) or re.match(r"^(\w+?)/(\w+): camoType: (?:\w+ → )?(\w+)", n_)
            if m_:
                camo.setdefault(m_.group(3), []).append("{{%s}} (%s)" % (m_.group(1), m_.group(2)))
    for ct_, units_ in camo.items():
        new_hl.append(f"🎨 Camouflage type set to {ct_}: " + ", ".join(dict.fromkeys(units_[:8])))
    names_t = [x.strip('"“” ') for x in out.get("new regional_titles text", []) if x.startswith(('"', "“"))]
    if ev_titles:
        new_hl.append("🏷️ New title: " + ", ".join(names_t if len(names_t) == len(ev_titles) else ev_titles))
    new_decals = list(dict.fromkeys(out.get("New decals", [])))
    names_d = [_unq(x) for x in out.get("new regional_decals text", []) if x.startswith(('"', "“"))]
    if new_decals and not any("decal" in h_.lower() for h_ in hl + new_hl):
        new_hl.append("🎨 New decal: " + ", ".join(names_d if len(names_d) == len(new_decals) else new_decals[:6]))
    hidden = [k_.strip("▄◄► ") for k_, v_ in out.items()
              if not k_.startswith(("Weapon", "Sensor", "Scene", "Game", "Entity", "Template", "__")) and "added hideFeature: !Marketplace" in v_]
    if hidden:
        new_hl.append("🛒 Hidden unless owned or Marketplace is available: " + ", ".join(hidden[:8]))
    new_mis = [m_.group(1) for r_ in out.get("Missions", []) for m_ in [re.match(r"^(\w+): added mission file", r_)]
               if m_ and not re.search(r"(^template_|_template$|_part$)", m_.group(1))]
    if new_mis:
        new_hl.append("🎯 New mission files: " + ", ".join(new_mis[:8]) + (f" (+{len(new_mis) - 8})" if len(new_mis) > 8 else ""))
    for nm_ in out.get("Popups", []):
        if nm_.startswith("new popup: "):
            new_hl.append("📣 New popup: " + nm_[len("new popup: "):])
    if out.get("Promo banners"):
        new_hl.append("📣 New banner: " + "; ".join(_pretty_banner(b_) for b_ in out["Promo banners"][:3]))
    by_map: dict = {}
    for r_ in out.get("Missions", []):
        m_ = re.match(r"^(\w+): ", r_)
        if m_:
            by_map[m_.group(1)] = by_map.get(m_.group(1), 0) + 1
    for mp_, cnt_ in by_map.items():
        if cnt_ >= 20:
            new_hl.append(f"🎯 {mp_.replace('_', ' ').title()}: mission reworked ({cnt_} changes)")
    moved: list = []                                         # objects edited with as many lines added as removed: moved around
    for r_ in out.get("Missions", []):
        m_ = re.match(r"^(\w+): \d+ file\(s\) edited \(\+(\d+)/−(\d+) lines\) — maps: (.+)$", r_)
        if m_ and int(m_.group(2)) >= 200 and int(m_.group(3)) >= 200 \
                and min(int(m_.group(2)), int(m_.group(3))) >= 0.8 * max(int(m_.group(2)), int(m_.group(3))):
            moved += [x for x in m_.group(4).split(", ") if x not in moved]
    if moved:
        new_hl.append("🎯 Mission objects probably moved on: " + ", ".join(moved[:8]))
    for r_ in out.get("Missions", []):
        m_ = re.match(r'^(\w+): .*?- "timeToLoseInstantDetection": ([\d.]+)', r_)
        if m_ and '+ "timeToLoseInstantDetection"' not in r_:
            new_hl.append(f"🎯 {m_.group(1).replace('_', ' ').title()}: time to lose instant detection removed (was {float(m_.group(2)):g} s)")
        m_ = re.match(r"^(\w+): airfield sounds disabled at (\d+) points$", r_)
        if m_:
            new_hl.append(f"🔇 {m_.group(1).replace('_', ' ').title()}: airfield sounds disabled (×{m_.group(2)})")
    return new_hl


def _hl_drop_speed(out: dict) -> list:
    """Submarine mines / torpedoes drop speed changes."""
    hl: list = []
    drops: dict = {}
    for subj, notes in out.items():
        for n_ in notes:
            m_ = re.match(r"^dropSpeed: ([\d.]+) → ([\d.]+)", n_)
            if subj.startswith("Weapon preset: ") and m_:
                drops.setdefault(f"{m_.group(1)} → {m_.group(2)} m/s", []).extend(x.replace("Weapon preset: ", "") for x in subj.split(", "))
    for chg_, presets in drops.items():
        hl.append(f"🚢 Drop speed of mines / torpedoes {chg_} on {len(set(presets))} loadouts")
    return hl


def _hl_gun_ammo(out: dict) -> list:
    """Ammunition / gun tweaks on vehicles (ground, naval)."""
    hl: list = []
    ammo: dict = {}
    for subj, notes in out.items():
        if subj.startswith(("Weapon", "Sensor", "Scene", "Level", "Damage", "Game", "Entity", "Template", "Mission")) or subj.startswith("__"):
            continue
        keep = [n for n in notes if re.match(r"^(bullets|reloadTime|reloadTimeMult|shotFreq|recoilMultiplier|bulletsCluster)\b", n)][:3]
        if keep:
            ammo.setdefault("; ".join(keep), []).append(subj)
    if ammo:
        hl.append("🔫 Gun / ammo changes: " + "; ".join(f"{', '.join(dict.fromkeys(v))}: {k}" for k, v in ammo.items())[:900])
    return hl


def _hl_new_texts(out: dict, hl: list, ev_titles: list) -> list:
    """New texts: controls, menus, missions, events…"""
    hl_out: list = []
    txt_bits = []
    for k, notes in out.items():
        m = re.match(r"^new (.+?) texts?$", k)
        if m and m.group(1) not in ("decal", "title", "medal") and not (
                (m.group(1) == "regional_decals" and any(h_.startswith("🎨 New decal") for h_ in hl))
                or (m.group(1) == "regional_titles" and ev_titles)):
            items = [_unq(n.split("\n")[0]) for n in notes if n.startswith(('"', "“")) and len(n.split("\n")[0]) < 60]
            if items:
                head = ", ".join(items[:6]) + (f" (+{len(items) - 6})" if len(items) > 6 else "")
                txt_bits.append(f"{m.group(1)}: {head}")
        elif k.endswith(" text changes") and notes:
            txt_bits.append("renamed: " + ", ".join(n.replace('"', "") for n in notes[:4] if "->" in n))
    if txt_bits:
        hl_out.append("📝 New texts: " + "; ".join(txt_bits))
    return hl_out


def build_highlights(files: list, new_v: dict, gone_v: dict, br_rep: dict, lang_items: list,
                     unlock_ids: dict, out: dict, img_out: list | None = None,
                     sound_lines: list | None = None, new_names: set | None = None) -> list:
    """The few lines worth reading first: new vehicles (tier, BR, event, release date), BR changes,
    events, decals / titles / profile frames / trophies, and the art that comes with new vehicles.
    Vehicle ids are written as {{id}} so they get their in-game names like everywhere else."""
    hl: list = []
    ph = lambda e: "{{" + e + "}}"
    more = lambda lst, n: f" (+{len(lst) - n} more)" if len(lst) > n else ""
    shop = next((f.get("patch") or "" for f in files if f["path"].endswith("char.vromfs.bin_u/config/shop.blkx")), "")
    tags = next((f.get("patch") or "" for f in files if f["path"].endswith("char.vromfs.bin_u/config/unittags.blkx")), "")

    inf_set = {m.group(2) for f in files if f.get("status") == "added"
               for m in [_UNIT_FILE_RE.search(f["path"])] if m and m.group(1) in _NOT_VEHICLE_DIRS}
    inf_new = {k: v for k, v in new_v.items() if k in inf_set}             # infantry: own line, not a vehicle
    new_all, new_v = new_v, {k: v for k, v in new_v.items() if k not in inf_set}
    events: dict = {}
    new_lines: list = []
    for ent, (cc, facts) in new_v.items():
        bits = [x for x in facts if x.startswith("tier ")]
        bits += ["BR " + x[4:] for x in facts if x.startswith("BR: ")]
        bits += [x for x in facts if x.startswith("premium:")]
        shop_a = _added_block_attrs(shop, ent, ("event", "gift"))
        if shop_a.get("event"):
            bits.append(f"event {shop_a['event']}")
            events.setdefault(shop_a["event"], []).append(ent)
        rel = _added_block_attrs(tags, ent, ("releaseDate",)).get("releaseDate")
        if rel:
            bits.append("release " + rel[:10])
        tail = " — " + " · ".join(bits) if bits else ""
        new_lines.append((tail, ent[:8], ph(ent) + (f" [{cc}]" if cc else "")))
    by_bits: dict = {}                                       # same facts and same id family (f_16c_block_50_*): one line
    for tail_, fam_, who_ in new_lines:
        by_bits.setdefault((tail_, fam_), []).append(who_)
    for (tail_, _fam_), who in by_bits.items():              # several variants with the same facts share one line
        if len(who) >= 3:
            hl.append("🆕 " + ", ".join(who) + tail_)
        else:
            hl.extend("🆕 " + w_ + tail_ for w_ in who)
    for ent, (cc, facts) in inf_new.items():
        tb = [x for x in facts if x.startswith("tier ")] + ["BR " + x[4:] for x in facts if x.startswith("BR: ")]
        hl.append("🪖 New infantry: " + ph(ent) + (f" [{cc}]" if cc else "") + (" — " + " · ".join(tb) if tb else ""))
    if gone_v:
        hl.append("🗑️ Removed: " + ", ".join(ph(e) for e in gone_v))

    hl.extend(_hl_br_changes(br_rep, new_v, ph))
    hl.extend(_hl_events_unlocks(lang_items, events, unlock_ids, ph))
    img_hl, _art = _hl_images(files, ph, img_out)
    hl.extend(img_hl)
    # Economy summary: how many vehicles, and which way each price moved
    hl.extend(_hl_economy(out))
    hl.extend(_hl_missions(out))
    veh_skip = ("Weapon", "Sensor", "Scene", "Level", "Game", "Entity", "Template", "Missions", "Hangar")
    hl.extend(_hl_vehicle_features(out, new_v, new_names, veh_skip))
    hl.extend(_hl_vehicle_systems(out, veh_skip))
    # Sensors: new entries in the detection lists, newly enabled bands
    hl.extend(_hl_sensors_techtree(out))
    # Loadout changes per vehicle, vehicles with the same change grouped
    hl.extend(_hl_loadouts(out))
    hl.extend(_hl_misc_features(out))
    ev_titles = [n_[len("new title: "):] for n_ in out.get("Event unlocks", []) if n_.startswith("new title: ")]
    hl.extend(_hl_cosmetics(out, hl, ev_titles))
    hl.extend(_hl_drop_speed(out))
    hl.extend(_hl_gun_ammo(out))
    hl.extend(_hl_new_texts(out, hl, ev_titles))
    # Weapons whose behaviour changed (lock mode, ranges, guidance timings…): one card, grouped by identical change
    hl.extend(_hl_weapons_rebalanced(out))
    # Modification tree changes per vehicle (removed / added / reworked), ids as in the game files
    hl.extend(_hl_modifications(out))
    hl.extend(_hl_skins(files, ph))
    for n_ in out.get("Missions", []):
        if "join-in-progress" in n_:
            hl.append("🗺️ Mission: " + _one_line(n_, 400))
    hl.extend(_hl_sounds(files, sound_lines))
    if out.get("New trophy texts"):
        t = out["New trophy texts"]
        hl.append("🏆 New trophy: " + ", ".join(t))
    models = unit_model_notes(files, new_all)
    top = [l for l in models if l.startswith("🚂")] + preorder_notes(lang_items)     # rare finds: very first
    low = [l for l in models if not l.startswith("🚂")]                              # models: after new vehicles
    k = sum(1 for l in hl if l.startswith("🆕"))
    hl[k:k] = low
    return top + hl


def unlock_notes(patch: str) -> list:
    """New unlock ids grouped by type, with the unlock condition when it is visible
    (ids that only move/rewrite are ignored)."""
    gone = set(re.findall(r'(?m)^-\s+"id": "([^"]+)"', patch))
    objs = [o for o in _added_unlock_objects(patch) if o.get("id") and o["id"] not in gone]
    seen = {o["id"] for o in objs}
    added = re.findall(r'(?m)^\+\s+"id": "([^"]+)",\n(?:\+.*\n){0,3}?\+\s+"type": "([^"]+)"', patch)
    groups: dict = {}
    for ident, typ in added:
        if ident not in gone and ident not in seen:
            groups.setdefault(typ, []).append(ident)
    out = []
    skins: dict = {}
    for o in objs:
        cond = _unlock_condition(o)
        if o.get("type") == "skin" and "/" in o["id"]:
            veh, skin = o["id"].split("/", 1)
            skins.setdefault(veh, []).append(f"{skin}" + (f" ({cond})" if cond else ""))
            continue
        typ_label = "profile picture" if str(o["id"]).startswith("cardicon_") else o.get("type", "unlock")
        line = f"new {typ_label}: {o['id']}"
        if cond:
            line += f" — {cond}"
        out.append(line)
    for veh, lst in skins.items():
        out.insert(0, f"new skins for {veh}: " + "; ".join(lst))
    for typ, ids in groups.items():
        out.append(f"{len(ids)} new unlock(s) [{typ}]: " + ", ".join(ids))
    return out


# vehicle definition files (group 2 = vehicle id); tankmodels/ holds e.g. the Roland SAM carriers
VEHICLE_FILE_RE = re.compile(r"^aces\.vromfs\.bin_u/(?:gamedata/(flightmodels(?:/fm)?|groundmodels|units/[^/]+)"
                             r"|tankmodels)/([^/]+)\.blkx?$")

SUB_RE = re.compile(r"submarine|torpedo|hydrophone|sonar|periscope|ballast|noise (?:radius|source|level)"
                    r"|(?:^|[_/])sub(?:[_/]|$)", re.IGNORECASE)

LANG_KINDS = (("controls_help.csv", "control help"), ("controls.csv", "control"),("units_weaponry.csv", "weapon"),
              ("units_modifications.csv", "modification"), ("units.csv", "vehicle"),
              ("missions_hints.csv", "hint"), ("encyclopedia.csv", "encyclopedia"),
              ("unlocks_", "unlock"), ("menu", "UI"), ("ui.csv", "UI"), ("inf.csv", "infantry"),
              ("missions_objectives.csv", "mission objective"), ("missions_versus.csv", "mission title"),
              ("special_events.csv", "event"), ("regional_trophies.csv", "pack"))


# key patterns that identify a special kind of text whatever csv it lives in
KEY_KINDS = ((re.compile(r"(^|[/_])armou?r_?(class|type)", re.I), "armour type"),
             (re.compile(r"(^|[/_])transmission", re.I), "transmission model"))


def _lang_kind(base: str) -> str:
    for prefix, kind in LANG_KINDS:
        if (base == prefix) if prefix.endswith(".csv") else base.startswith(prefix):
            return kind
    return base.rsplit(".", 1)[0]


def _one_line(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s.replace("\\n", " ")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def group_lang_items(items: list) -> dict:
    """Turn raw English text changes [(csv, key, old, new)] into themed sections like the
    hand-written posts: 'new submarine UI texts', 'new weapon texts' (name + description),
    'submarine hint text changes' (old -> new), 'removed vehicle texts' ..."""
    buckets: dict = {}
    weapons: dict = {}
    # keys living in the same text group (key prefix before the last "/") as a submarine text
    # belong to the same feature: 'hud/torpedo_run' pulls in 'hud/zigzag' and 'hud/circle'.
    sub_dirs = {(base, key.rsplit("/", 1)[0]) for base, key, o, n in items
                if "/" in key and (SUB_RE.search(key) or SUB_RE.search(n or o or ""))}
    for base, key, o, n in items:
        kind = _lang_kind(base)
        ship_key = kind == "control help" and re.search(r"(^|[/_])ship", key, re.I) \
            and not SUB_RE.search(key)          # explicit surface-ship help text: never pulled into 'submarine'
        is_sub = not ship_key and (SUB_RE.search(key) or SUB_RE.search(n or o or "")
                                   or ("/" in key and (base, key.rsplit("/", 1)[0]) in sub_dirs))
        topic = "submarine " if is_sub else ("ship " if ship_key else "")
        # help-page texts carry their target in the key: controls/help/ship/..., controls/help/submarine/...
        # (a ship text may well mention 'submarine' — "Hunting submarines" — it is still a ship text)
        mk = re.search(r"/help/(ship|submarine)(?:[/_]|$)", key)
        if mk:
            topic = mk.group(1) + " "
            kind = "control help" if kind == "control" else kind
        if key.startswith("cardicon_"):                 # profile pictures: name + description pair
            kind = "profile picture"
        elif base == "inf.csv":
            if re.search(r"_\d+$", key):               # alternate names of an infantry weapon: its _shop line says it all
                continue
            if key.endswith("_shop") or key.startswith("weapons/"):
                kind = "infantry weapon"
        for rx, special in KEY_KINDS:       # armour types, transmission models ... live in units.csv
            if rx.search(key):
                kind = special
                break
        if o is None and n:
            if kind in ("weapon", "modification", "profile picture", "infantry weapon"):   # name + description pairs
                stem = re.sub(r"(/short|/desc|/name|_short|_desc|_shop)$", "", key)
                w = weapons.setdefault((kind, stem), {})
                w["desc" if re.search(r"(/desc|_desc)$", key) else "name"] = _one_line(n, 120)
                continue
            buckets.setdefault(("new", topic, kind), []).append(f"\"{_one_line(n, 110)}\"")
        elif n is None:
            buckets.setdefault(("removed", topic, kind), []).append(f"\"{_one_line(o, 80)}\"" if o else key)
        else:
            buckets.setdefault(("changed", topic, kind), []).append(
                f"\"{_one_line(o, 90)}\" -> \"{_one_line(n, 90)}\"")
    for (kind, stem), w in weapons.items():
        name = w.get("name") or w.get("desc") or stem
        buckets.setdefault(("new", "", kind), []).append(
            f"\"{name}\"" + (f"\n    - \"{w['desc']}\"" if w.get("name") and w.get("desc") else ""))
    out: dict = {}
    for (verb, topic, kind), notes in buckets.items():
        notes = list(dict.fromkeys(notes))
        plural = "text" if len(notes) == 1 else "texts"
        if verb == "changed":
            title = f"{topic}{kind} text changes"
        else:
            title = f"{verb} {topic}{kind} {plural}"
        out[title] = notes
    return out


INFANTRY_UNIT_RE = re.compile(r"^aces\.vromfs\.bin_u/gamedata/units/humans/([^/]+)\.blkx?$")
REVERT_MIN_FILES = 3
REVERT_RATIO = 0.6


def base_of(path: str) -> str:
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


def revert_note(files: list, sha: str, parent_sha: str | None) -> list:
    """Spot a commit that undoes its parent (the datamine author often reverts and re-adds a whole
    update, e.g. 2.61.0.46 reverts 45 and 2.61.0.47 re-adds it). A file is 'mirrored' when its
    additions/deletions are the parent's deletions/additions. Returns markdown lines, [] if not a revert."""
    mine = [f for f in files if f["path"] != "version"]
    if not parent_sha or len(mine) < REVERT_MIN_FILES or len(files) >= FILES_PER_PAGE:
        return []
    data = github_get(f"{API_BASE}/commits/{parent_sha}?per_page={FILES_PER_PAGE}&page=1")
    pfiles = (data or {}).get("files") if isinstance(data, dict) else None
    if not pfiles or len(pfiles) >= FILES_PER_PAGE:
        return []
    pmap = {f["filename"]: (f.get("additions", 0), f.get("deletions", 0)) for f in pfiles}
    mirrored, other = 0, []
    for f in mine:
        p = pmap.get(f["path"])
        if p and (f.get("additions", 0), f.get("deletions", 0)) == (p[1], p[0]) and (p[0] or p[1]):
            mirrored += 1
        else:
            other.append(f["path"])
    if mirrored / len(mine) < REVERT_RATIO:
        return []
    pmsg = (((data.get("commit") or {}).get("message") or "").splitlines() or [""])[0][:60]
    lines = [f"- **Looks like a revert of {parent_sha[:8]}{f' ({pmsg})' if pmsg else ''}**: "
             f"{mirrored}/{len(mine)} files mirror its changes (additions ↔ deletions)"]
    if other:
        short = [o.rsplit("/", 1)[-1] for o in other]
        lines.append(f"  - not part of the revert ({len(other)}): " + ", ".join(short[:8])
                     + (f", … (+{len(short) - 8})" if len(short) > 8 else ""))
    return lines


def _group_label(subjects: list) -> str:
    """Readable title for a group of subjects sharing one change (was always 'N units/files')."""
    for pre, label in (("Weapon preset: ", "loadouts"), ("Weapon: ", "weapons"), ("Sensor: ", "sensors"),
                       ("Entity templates: ", "entity templates"), ("Scene: ", "scenes"), ("Level: ", "levels")):
        if all(x.startswith(pre) for x in subjects):
            return f"{label} with the same change"
    if all("." in x or "/" in x for x in subjects):
        return "files with the same change"
    return "vehicles / units with the same change"


def _dedupe_names(line: str) -> str:
    """Two ids can share one display name ("F-35A, F-35A"): keep each name once in the image / weapon cards."""
    def uniq(txt):
        seen, out = set(), []
        for t in txt.split(", "):
            if t not in seen:
                seen.add(t)
                out.append(t)
        return ", ".join(out)
    if line.startswith("🖼️"):
        return "; ".join(
            (lambda h, sep, b: h + sep + uniq(b))(*it.rpartition(": ")) if "vehicle art" in it or it.startswith("🖼️ New vehicle art") else it
            for it in line.split("; "))
    if line.startswith(("📈 BR no longer hidden", "🎯 Night vision enabled")):
        head, sep, names = line.partition(": ")
        return head + sep + uniq(names)
    if line.startswith("🧰 New weapon"):
        head, sep, names = line.partition(": ")
        return head + sep + uniq(names)
    if line.startswith("🚀"):
        return "; ".join((lambda n, sep, rest: uniq(n) + sep + rest)(*it.partition(": ")) if i else
                         (lambda h, sep, rest: h + sep + (lambda n2, s2, r2: uniq(n2) + s2 + r2)(*rest.partition(": ")))(*it.partition(": "))
                         for i, it in enumerate(line.split("; ")))
    if line.startswith("🔫"):
        groups: dict = {}
        for it in line[len("🔫 Gun / ammo changes: "):].split("; "):
            names, sep, change = it.partition(": ")
            if not sep or names.startswith(("bullets", "reloadTime", "shotFreq", "recoilMultiplier")):
                continue
            for nm in names.split(", "):
                nm = re.sub(r"^[^\w({\[_]+", "", nm)
                if nm not in groups.setdefault(change, []):
                    groups[change].append(nm)
        return "🔫 Gun / ammo changes: " + "; ".join(f"{', '.join(v)}: {k}" for k, v in groups.items())
    return line


@dataclass
class MissionGroup:
    n_files: int = 0
    adds: int = 0
    dels: int = 0
    kinds: set = field(default_factory=set)
    lines: list = field(default_factory=list)
    maps: list = field(default_factory=list)


def detail_notes(files: list, sha: str, resolve_names: bool = True, parent_sha: str | None = None) -> dict:
    """Detailed analysis of a commit: ordered {subject: [notes]} built from the patches.
    Sections: one per vehicle flight/ground model, shop entries, game params, UI code, texts."""
    out: dict[str, list] = {}
    if resolve_names:
        fill_missing_patches(files, sha, parent_sha)
    progress(0.88, "p_build")
    rev = revert_note(files, sha, parent_sha) if resolve_names else []
    if rev:
        out["__revert__"] = rev
    if sha in LARGE_COMMITS:
        out["Large commit" + (" (partial analysis)" if LARGE_COMMITS[sha] is LARGE_WARNING_RAW else " (analysed with git)")] = list(LARGE_COMMITS[sha])
    stems = {}
    # Big lang files come without a patch from GitHub: rebuild it from the two raw versions.
    missing = [f for f in files if not f.get("patch") and f.get("status") == "modified"
               and re.match(r"^(regional-)?lang\.vromfs\.bin_u/lang/[^/]+\.csv$", f["path"])]
    if missing and parent_sha and resolve_names:
        for f in missing[:3]:
            new_l, old_l = raw_lines(sha, f["path"]), raw_lines(parent_sha, f["path"])
            if new_l and old_l:
                so, sn = set(old_l), set(new_l)
                f["patch"] = "@@ -1 +1 @@\n" + "\n".join(
                    ["-" + l for l in old_l if l not in sn and l.strip()]
                    + ["+" + l for l in new_l if l not in so and l.strip()])
    for f in files:
        patch, path = f.get("patch"), f["path"]
        if not patch:
            continue
        m = VEHICLE_FILE_RE.match(path)
        if m:
            stems[path] = m.group(2)
    lang_only, lang_files = [0], []
    lang_items: list = []
    code_files: list = []
    code_paths: list = []
    mission_groups: dict[str, MissionGroup] = {}
    sub_spawns: dict = {}
    newv, gonev = new_vehicles(files, sha, parent_sha)
    br_rep = br_report(files, sha, parent_sha) if resolve_names else {}
    ids = set(stems.values()) | set(newv) | set(br_rep.get("modes", {}) and
                                    {e for v in br_rep["modes"].values() for e, _, _ in v}) \
        | set(br_rep.get("penalties", {}))
    names = unit_display_names(sorted(ids), sha) if (ids and resolve_names) else {}
    mods = {m for lst in br_rep.get("penalties", {}).values() for m, _, _ in lst}
    mod_names = lang_names(sha, "units_modifications.csv",
                           {m: [m, f"modification/{m}", f"{m}/short"] for m in mods}) if mods else {}
    if br_rep:
        out["__br__"] = format_br_report(br_rep, names, mod_names)
    lines = []
    for title, group in (("New vehicle(s)", newv), ("Removed vehicle(s)", gonev)):
        if group:
            lines.append(f"- **{title}**:")
            for ent, (cc, facts) in group.items():
                lines.append(f"  - **{{{{{ent}}}}}{f' [{cc}]' if cc else ''}**:")
                lines += [f"    - {x}" for x in facts]
    if lines:
        out["__new__"] = lines
    new_only, gone_only = dict(newv), dict(gonev)
    newv = {**newv, **gonev}
    for verb, st in (("added", "added"), ("removed", "removed")):
        ids = sorted({INFANTRY_UNIT_RE.match(f["path"]).group(1) for f in files
                      if f.get("status") == st and INFANTRY_UNIT_RE.match(f["path"])} - set(newv))
        # (ids already listed under "New/Removed vehicle(s)" with their tier/BR/hidden facts are not repeated)
        if ids:
            out.setdefault("Infantry", []).append(f"{verb}: " + ", ".join("{{" + i + "}}" for i in ids))

    inf_ids = {INFANTRY_UNIT_RE.match(f["path"]).group(1) for f in files
               if f.get("status") in ("added", "removed") and INFANTRY_UNIT_RE.match(f["path"])}

    for f in files:
        patch, path = f.get("patch"), f["path"]
        if INFANTRY_UNIT_RE.match(path) and f.get("status") in ("added", "removed"):
            continue                       # reported once in the "Infantry" section
        if not patch and f.get("status") in ("added", "removed") and path.startswith("mis.vromfs.bin_u/") \
                and path.endswith((".blk", ".blkx")):
            n_lines = f.get("additions", 0) + f.get("deletions", 0)
            out.setdefault("Missions", []).append(
                f"{base_of(path)}: {f['status']} mission file ({n_lines} lines)")
            continue
        if not patch:
            # GitHub omits the diff of very large changes (e.g. a damage model rewritten from
            # scratch): say so instead of staying silent about a vehicle that clearly changed.
            vm = VEHICLE_FILE_RE.match(path)
            if vm and f.get("status") == "modified" and (f.get("changes") or 0) >= 400:
                out.setdefault("{{" + vm.group(2) + "}}", []).append(
                    f"heavily reworked: {f['changes']} lines changed (diff too large for the API)")
            continue
        base = path.split("/")[-1]
        if f.get("status") == "added" and path in stems:
            continue                       # whole new vehicle model: covered by "New vehicle(s)"
        if path in stems:
            subj = names.get(stems[path]) or _pretty_id(stems[path])
            notes = [n for n in blk_notes(patch)
                     if not (n.startswith("added addMrank") and br_rep.get("penalties"))]
            notes = condense_loadout_notes(notes)
            if notes:
                out.setdefault(subj, []).extend(notes)
        elif SHOP_PATCH_PATH_RE.search(path) or WPCOST_PATH_RE.search(path):
            is_wp = bool(WPCOST_PATH_RE.search(path))
            resolver = make_wpcost_resolver(sha) if is_wp else (
                make_header_resolver(sha, path) if re.search(r"config/shop\.blkx?$", path) else None)
            for ent, note in _shop_flag_notes(patch, resolver, any_indent=resolver is not None and not is_wp):
                if ent in newv:
                    continue
                out.setdefault("{{" + ent + "}}", []).append(note)
            for ent, prev, nxt in _shop_moves(patch):
                if ent in newv:
                    continue
                txt = "moved in the shop tree: now " + (f"before {{{{{nxt}}}}}" if nxt else "last")
                if prev:
                    txt += f" (was after {{{{{prev}}}}})"
                out.setdefault("{{" + ent + "}}", []).append(txt)
        elif path.endswith("config/rank.blkx"):
            rq = rank_req_notes(patch, raw_lines(sha, path))
            if rq:
                out.setdefault("Tech tree requirements", []).extend(rq)
        elif path.endswith("config/game_settings.blkx"):
            gs = game_settings_notes(patch)
            if gs:
                out.setdefault("Game settings", []).extend(gs)
        elif path.endswith("config/unittags.blkx"):
            for ent, note in unittag_notes(patch, make_wpcost_resolver(sha, path)):
                if ent in newv:
                    continue
                out.setdefault("{{" + ent + "}}", []).append(note)
        elif path.startswith("mis.vromfs.bin_u/"):
            mn = mission_notes(patch)
            if re.search(r'(?m)^-\s*"file": "[^"]*players_adjuster_template', patch) \
                    and not re.search(r'(?m)^\+\s*"file": "[^"]*players_adjuster_template', patch):
                mn.insert(0, "no longer scales AI units / ticket cost with the number of players "
                             "(players_adjuster_template removed)")
            snd_off = len(re.findall(r'(?m)^\+\s+"playAirfieldSound": false', patch)) \
                - len(re.findall(r'(?m)^-\s+"playAirfieldSound": false', patch))
            if snd_off > 0 and f.get("status") not in ("added", "removed"):
                mn.append(f"airfield sounds disabled at {snd_off} points")
            if f.get("status") in ("added", "removed"):
                # a whole mission file coming or going (e.g. the Counterattack maps re-added by a revert)
                n_lines = f.get("additions", 0) + f.get("deletions", 0) or len(patch.splitlines())
                mn = [f"{f['status']} mission file ({n_lines} lines)"] + mn[:4]
            sub_rm = len(re.findall(r'(?m)^-\s+"name": "[^"]*submarine[^"]*spawn[^"]*"', patch)) \
                - len(re.findall(r'(?m)^\+\s+"name": "[^"]*submarine[^"]*spawn[^"]*"', patch))
            if sub_rm > 0:
                parts_ = path.split("/missions/", 1)[-1].split("/")
                at = next((i for i, x in enumerate(parts_) if x in ("ports", "airfields", "mainareas", "spawns")), len(parts_) - 1)
                sub_spawns[parts_[max(at - 1, 0)]] = sub_spawns.get(parts_[max(at - 1, 0)], 0) + sub_rm
            sibling = sum(1 for x in files if x["path"].startswith("mis.vromfs.bin_u/") and x.get("patch"))
            if sibling > 2 and not mn:
                parts = path.split("/missions/", 1)[-1].split("/")
                kind = next((k for k in ("airfields", "spawns", "battleareas") if k in parts), None)
                grp = next((x for x in parts[::-1] if x not in ("airfields", "spawns", "battleareas")
                            and not x.endswith(".blkx")), parts[0])
                a = sum(1 for l in patch.splitlines() if l.startswith("+"))
                d_ = sum(1 for l in patch.splitlines() if l.startswith("-"))
                g = mission_groups.setdefault(grp, MissionGroup())
                mp_ = parts[-3] if grp == "static_units" and len(parts) >= 3 else base.rsplit(".", 1)[0]
                mp_ = re.sub(r"_bfd.*$|_norespawn$", "", re.sub(r"^(air|tank|ship|hel)_", "", mp_)).replace("_", " ").strip().title()
                if mp_ and mp_ not in g.maps:
                    g.maps.append(mp_)
                g.n_files += 1
                g.adds += a
                g.dels += d_
                for l in patch.splitlines():       # the changed lines themselves, e.g. +"spawnAtPeriscopeDepth": true
                    if l[:1] in "+-" and not l.startswith(("+++", "---")) and l[1:].strip():
                        g.lines.append(l[0] + " " + l[1:].strip().rstrip(","))
                if kind:
                    g.kinds.add(kind)
                continue
            for note in mn:
                out.setdefault("Missions", []).append(f"{base.rsplit('.', 1)[0]}: {note}")
            for key, val in re.findall(r'(?m)^-\s+"(is_subs_play)": (true|false)', patch):
                if not re.search(r'(?m)^\+\s+"%s":' % re.escape(key), patch):
                    out.setdefault("Missions", []).append(f"{base.rsplit('.', 1)[0]}: removed switch {key} (was {val})")
            if not mn:
                bn = blk_notes(patch)
                for n in bn:
                    out.setdefault("Missions", []).append(f"{base.rsplit('.', 1)[0]}: {n}")
        elif re.match(r"^regional\.vromfs\.bin_u/", path) or base == "downloadable_decals.blkx":
            for k, v in regional_notes(path, patch).items():
                out.setdefault(k, []).extend(v)
        elif re.match(r"^aces\.vromfs\.bin_u/config/hangar[\w]*\.blkx$", path) and hangar_notes(patch):
            for n in hangar_notes(patch):
                out.setdefault("Hangar", []).append(f"{base.rsplit('.', 1)[0]}: {n}")
        elif path.endswith("config/unlocks.blkx"):
            for n in unlock_notes(patch):
                out.setdefault("Unlocks", []).append(n)
        elif path.endswith("config/workshop.blkx"):
            for m in re.finditer(r'^\+\s+"setId": "([^"]+)"', patch, re.M):
                out.setdefault("Workshop", []).append(f"new item set: {m.group(1)}")
            for m in re.finditer(r'^-\s+"setId": "([^"]+)"', patch, re.M):
                out.setdefault("Workshop", []).append(f"removed item set: {m.group(1)}")
        elif re.match(r"^aces\.vromfs\.bin_u/", path) and path.endswith((".blkx", ".blk")):
            stem = base.rsplit(".", 1)[0]
            a_ = f.get("additions") if f.get("additions") is not None else sum(
                1 for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++"))
            d_ = f.get("deletions") if f.get("deletions") is not None else sum(
                1 for l in patch.splitlines() if l.startswith("-") and not l.startswith("---"))
            if f.get("status") in ("added", "removed"):
                notes = [f"{f['status']} file ({a_ + d_} lines)"]
            elif a_ + d_ > 400:
                notes = [f"large change: +{a_}/−{d_} lines"]
            else:
                notes = blk_notes(patch)
            if "/sensors/" in path:
                subj = f"Sensor: {stem}"
            elif "/weapons/" in path:
                subj = f"Weapon: {stem}"
            elif "/weaponpresets/" in path:
                subj = f"Weapon preset: {stem}"
            elif "/damage_model/" in path:
                subj = f"Damage model: {stem}"
            elif "/levels/" in path:
                subj = f"Level: {stem}"
            elif "/scenes/" in path:
                subj = f"Scene: {stem}"
            elif "wtlibs/templates" in path:
                subj = f"Template library: {stem}"
            elif path.startswith("aces.vromfs.bin_u/templates/"):
                rel = path.split("/templates/", 1)[1].rsplit(".", 1)[0]
                subj = f"Entity templates: {rel}"
                notes = _template_entry_notes(patch, sha, path) or notes
            elif "/templates/" in path:
                subj = f"Mission template: {path.split('/templates/', 1)[1].rsplit('.', 1)[0]}"
            elif "/environments/weather" in path:
                subj = f"Weather: {stem.replace('weather_types_', '').replace('_', ' ')}"
                notes = condense_weather_notes(notes)
            else:
                subj = f"Game parameters ({base})"
            if notes:
                out.setdefault(subj, []).extend(notes)
        elif path.endswith((".nut", ".das")):
            code_files.append((base, patch))
            code_paths.append(path)
        elif False:
            minus = [l[1:].strip() for l in patch.splitlines() if l.startswith("-") and l[1:].strip()]
            plus = [l[1:].strip() for l in patch.splitlines() if l.startswith("+") and l[1:].strip()]
            notes = [f"- {a[:90]}" for a in minus[:3]] + [f"+ {b[:90]}" for b in plus[:3]]
            if len(minus) > 3 or len(plus) > 3:
                notes.append(f"(… {len(minus)} lines removed, {len(plus)} added in total)")
            if notes:
                out.setdefault(f"Game code ({base})", []).extend(notes)
        elif path.endswith(".csv") and re.match(r"^(regional-)?lang\.vromfs\.bin_u/", path):
            partial = bool(f.get("patch_truncated"))   # live patches are complete; only a cut dump is not
            text, other = _lang_notes(patch)
            for key, o, n in text:
                if n is None and partial:
                    continue            # a cut diff makes 'removed' unreliable
                if any(key.startswith(v + "_") or key == v for v in newv) \
                        and not (base == "inf.csv" and key.endswith("_shop")):
                    continue            # names of a brand-new vehicle: covered above (infantry weapon names are not)
                if key.startswith("profile_header_") and o is None and n:
                    out.setdefault("New profile header texts", []).append(f"“{n}”")
                    continue
                if key.startswith("shop/group/") and o is None and n:
                    out.setdefault("New folder texts", []).append(f"“{n}”")
                    continue
                if key.startswith("workshop/") and o is None and n:
                    out.setdefault("New trophy texts", []).append(f"“{n}”")
                    continue
                lang_items.append((base, key, o, n))
            lang_only[0] += other
            lang_files.append(base)
    for section, notes in group_lang_items(lang_items).items():
        out.setdefault(section, []).extend(notes)
    # missions edited in the SAME way (same changed lines) are reported once, with the lines shown
    for mp, cnt in sub_spawns.items():
        out.setdefault("Missions", []).append(f"{mp}: submarine spawns removed ({cnt} spawn blocks)")
    sig_groups: dict = {}
    for grp, g in mission_groups.items():
        small = g.adds + g.dels <= 6 * g.n_files and g.lines        # few lines: show them, group identical edits
        sig = (tuple(sorted(set(g.lines))), ) if small else None
        if sig is None:
            out.setdefault("Missions", []).append(
                f"{grp}: {g.n_files} file(s) edited (+{g.adds}/−{g.dels} lines)"
                f"{' — ' + ', '.join(sorted(g.kinds)) if g.kinds else (' — maps: ' + ', '.join(g.maps[:6]) if g.maps and g.n_files <= 6 else '')}")
        else:
            sig_groups.setdefault(sig, []).append(grp)
    for (lines,), grps in sig_groups.items():
        shown = "; ".join(lines[:4]) + (f"; … (+{len(lines) - 4})" if len(lines) > 4 else "")
        out.setdefault("Missions", []).append(f"{', '.join(grps)}: {shown}")
    unlock_ids: dict = {}
    for f in files:
        if f["path"].endswith("char.vromfs.bin_u/config/unlocks.blkx") and f.get("patch"):
            unlock_ids.update(added_unlock_ids(f["patch"]))
    hl_imgs: list = []
    snd_lines = sound_notes(files, sha, parent_sha) if resolve_names and parent_sha else None
    new_names = {names.get(i) or _pretty_id(i) for i in new_only}
    hl = build_highlights(files, new_only, gone_only, br_rep, lang_items, unlock_ids, out, hl_imgs, snd_lines, new_names)
    if hl:
        out = {"__highlights__": hl, **out}
        if hl_imgs:
            out["__images__"] = hl_imgs
    for ent in inf_ids:                     # pure add/remove attribute noise of whole infantry units
        key = "{{" + ent + "}}"
        if key in out and all(re.match(r"^(tag |added |removed )", n) for n in out[key]):
            out.pop(key)
    ph = set()
    for subj, notes in out.items():
        for txt in [subj] + list(notes):
            ph.update(re.findall(r"\{\{([^}]+)\}\}", txt))
    if ph and resolve_names:
        have = {k: v for k, v in names.items() if k in ph}
        extra = {x for x in ph if x[:2] in ("w:", "m:")}
        have.update(unit_display_names(sorted(ph - set(have) - extra), sha))
        for pre, csvs, cand in (("w:", ("units_weaponry.csv",), lambda i: (lambda j: [i, j, f"{j}_sam", f"{i}_sam", f"{j}_missile", f"weapons/{j}/short", f"weapons/{i}/short",
                                                                        f"weapons/{j}", f"weapons/{i}"])(re.sub(r"^\d+mm_|_user_cannon$", "", i))),
                                ("m:", ("units_weaponry.csv", "units_modifications.csv"), lambda i: [f"modification/{i}", i])):
            ids = sorted(x[2:] for x in extra if x.startswith(pre))
            for csv in csvs:
                got = lang_names(sha, csv, {i: cand(i) for i in ids if pre + i not in have})
                have.update({pre + i: t for i, t in got.items()})
            have.update({pre + i: _pretty_id(i) for i in ids if pre + i not in have})
            if pre == "w:":
                for i in ids:
                    have[pre + i] = re.sub(r"\s+User Cannon$", "", have[pre + i])
        names = {**names, **have}
    sub = lambda t: re.sub(r"\{\{([^}]+)\}\}", lambda m: names.get(m.group(1)) or m.group(1), t)
    renamed: dict = {}
    nodeco = lambda n: re.sub(r"^[^\w({\[_]+", "", n) or n
    sub_hl = lambda t: re.sub(r"\{\{([^}]+)\}\}", lambda m: nodeco(names.get(m.group(1)) or m.group(1)), t)
    for subj, notes in out.items():
        # in-game name decorations (◊ ▄ ◄ ☢ …) mark variants of the same vehicle: drop them
        clean = re.sub(r"^[^\w({\[_]+", "", sub(subj)) or sub(subj)
        renamed.setdefault(clean, []).extend((sub_hl if subj in ("__highlights__", "__images__") else sub)(n) for n in notes)
        if subj == "__highlights__":
            renamed[clean] = [_dedupe_names(n) for n in renamed[clean]]
    out = {k: list(dict.fromkeys(v)) for k, v in renamed.items()}
    if len(code_files) <= 3:
        for base_, patch_ in code_files:
            mapping = nut_mapping_note(patch_)
            if mapping:
                out.setdefault(f"Game code ({base_})", []).append(mapping)
                continue
            minus =[l[1:].strip() for l in patch_.splitlines() if l.startswith("-") and l[1:].strip()]
            plus = [l[1:].strip() for l in patch_.splitlines() if l.startswith("+") and l[1:].strip()]
            notes = [f"- {a[:90]}" for a in minus[:3]] + [f"+ {b[:90]}" for b in plus[:3]]
            if len(minus) > 3 or len(plus) > 3:
                notes.append(f"(… {len(minus)} lines removed, {len(plus)} added in total)")
            if notes:
                out.setdefault(f"Game code ({base_})", []).extend(notes)
    elif code_files:
        adds = sum(1 for _, pt in code_files for l in pt.splitlines() if l.startswith("+"))
        dels = sum(1 for _, pt in code_files for l in pt.splitlines() if l.startswith("-"))
        sample = ", ".join(b for b, _ in code_files[:6])
        out.setdefault("Game code", []).append(
            f"{len(code_files)} scripts modified (+{adds}/−{dels} lines): {sample}…")
        areas: dict = {}
        for (b, pt), pth in zip(code_files, code_paths):
            rel = re.sub(r"^[^/]+\.vromfs\.bin_u/", "", pth).split("/")[:-1]
            a = areas.setdefault("/".join(rel[:3]) or "(root)", [0, 0, 0, []])
            a[0] += 1
            a[1] += sum(1 for l in pt.splitlines() if l.startswith("+") and not l.startswith("+++"))
            a[2] += sum(1 for l in pt.splitlines() if l.startswith("-") and not l.startswith("---"))
            a[3].append(b.rsplit(".", 1)[0])
        if len(areas) > 1 or len(code_files) > 6:
            for area, (n_, ad, de, names_) in sorted(areas.items(), key=lambda kv: -kv[1][0])[:8]:
                out["Game code"].append(f"{area}: {n_} script(s) (+{ad}/−{de}): "
                                        + ", ".join(names_[:6]) + (f", … (+{len(names_) - 6})" if len(names_) > 6 else ""))
        # recurring refactors are worth naming
        blob = "\n".join(pt for _, pt in code_files)
        if "performDelayed" in blob and "defer(" in blob:
            out["Game code"].append("pattern: guiScene.performDelayed(...) replaced by defer(...) "
                                    f"({len(re.findall(r'(?m)^-.*performDelayed', blob))} call sites)")
    img_groups: dict = {}
    frames: dict = {}                      # animation frames: <dir>/<name>_NNN.png
    for f in files:
        if f.get("status") not in ("added", "modified") \
                or not re.search(r"\.(png|jpg|jpeg|webp|avif|svg)$", f["path"], re.I):
            continue
        p, verb = f["path"], ("new" if f["status"] == "added" else "changed")
        stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        fm = re.match(r"^(.*?)_(\d{2,4})$", stem)
        if fm:
            frames.setdefault((p.rsplit("/", 1)[0], fm.group(1)), []).append((verb, p, stem))
            continue
        label = f"{verb} submarine images" if SUB_RE.search(stem) else f"{verb} images"
        img_groups.setdefault(label, []).append(f"[{stem}]({RAW_BASE}/{p})")
    for (d_, name), fr in frames.items():
        if len(fr) < 4:
            for verb, p, stem in fr:
                img_groups.setdefault(f"{verb} images", []).append(f"[{stem}]({RAW_BASE}/{p})")
            continue
        n_new = sum(1 for v, _, _ in fr if v == "new")
        first = sorted(fr, key=lambda x: x[2])[0]
        img_groups.setdefault("animated images", []).append(
            f"[{name}]({RAW_BASE}/{first[1]}): {len(fr)} frames touched"
            + (f" ({n_new} new, {len(fr) - n_new} changed)" if n_new else " (all changed)"))
    if "Hangar" in out:                    # same change copied into every seasonal hangar config
        byn: dict = {}
        for line in out["Hangar"]:
            fn, _, txt = line.partition(": ")
            byn.setdefault(txt, []).append(fn)
        out["Hangar"] = [f"{txt} ({fns[0]}" + (f" + {len(fns) - 1} seasonal variant(s))" if len(fns) > 1 else ")")
                         for txt, fns in byn.items()]
    for label, links in img_groups.items():
        out[label] = list(links)
    for subj, notes in out.items():
        if subj.startswith("__"):
            continue
        if "removed hideFeature (!Marketplace)" in notes and "added showOnlyWhenBought: true" in notes:
            notes[:] = [n for n in notes if n not in ("removed hideFeature (!Marketplace)",
                                                      "added showOnlyWhenBought: true")]
            notes.append("visibility: hidden unless the player owns it or has access to the Marketplace "
                         "→ hidden unless the player owns it")
        if "removed showOnlyWhenBought (true)" in notes and "added hideFeature: !Marketplace" in notes:
            notes[:] = [n for n in notes if n not in ("removed showOnlyWhenBought (true)",
                                                      "added hideFeature: !Marketplace")]
            notes.append("visibility: hidden unless the player owns it (all platforms) → hidden unless the "
                         "player owns it or has access to the Marketplace (all platforms)")
        plat = next((re.match(r"^no longer limited to platforms \((.*)\)$", n) for n in notes
                     if n.startswith("no longer limited to platforms (")), None)
        if plat and "added showOnlyWhenBought: true" in notes:
            notes[:] = [n for n in notes if n != "added showOnlyWhenBought: true"
                        and not n.startswith("no longer limited to platforms (")]
            notes.append(f"visibility: shown on {plat.group(1)} → hidden unless the player owns it (all platforms)")
    merged: dict = {}
    for subj, notes in list(out.items()):
        if subj in SPECIAL_KEYS:
            continue
        key = tuple(notes)
        merged.setdefault(key, []).append(subj)
    if any(len(v) > 1 for v in merged.values()):
        keep = {k: out[k] for k in SPECIAL_KEYS if k in out}
        done = set()
        for subj, notes in out.items():
            if subj in SPECIAL_KEYS:
                continue
            k = tuple(notes)
            if k in done:
                continue
            done.add(k)
            subjects = merged[k]
            # 800 ships sharing one change must not become an 800-name title
            if len(subjects) <= 4:
                keep[", ".join(subjects)] = notes
            else:
                # same change on many units (e.g. a hull magnetic moment on every ship):
                # one section, the list of units as a compact last line
                shown = ", ".join(subjects[:40]) + (f", … (+{len(subjects) - 40})" if len(subjects) > 40 else "")
                title = f"{len(subjects)} {_group_label(subjects)}"
                while title in keep:            # two groups of the same size must not overwrite each other
                    title += " "
                keep[title] = notes + [f"applies to: {shown}"]
        out = keep
    if lang_only[0]:
        out.setdefault("Localization", []).append(
            f"{lang_only[0]} text key(s) changed only in other languages "
            f"({len(lang_files)} lang files; big files may be partial)")
    return out


def format_detail_markdown(details: dict, version_line: str | None = None, full: bool = False) -> str:
    """Discord-style nested bullet list (copy/paste ready)."""
    lines = []
    if version_line:
        lines.append(f"## {version_line}")
    if details.get("__highlights__"):
        lines.append("- **⭐ Highlights**:")
        lines.extend(f"  - {x}" for x in details["__highlights__"])
    lines.extend(details.get("__revert__", []))
    lines.extend(details.get("__new__", []))
    lines.extend(details.get("__br__", []))
    shown = 0
    for subj, notes in details.items():
        if subj in SPECIAL_KEYS:
            continue
        if not full and shown >= MAX_REPORT_SECTIONS:
            rest = sum(1 for k in details if k not in SPECIAL_KEYS) - shown
            lines.append(f"- *… {rest} more sections not shown (DATAMINE_MAX_SECTIONS={MAX_REPORT_SECTIONS})*")
            break
        shown += 1
        lines.append(f"- **{subj}**:")
        for n in (notes if full else notes[:DETAIL_MAX_PER_SUBJECT]):
            lines.append(f"  - {n}")
        if not full and len(notes) > DETAIL_MAX_PER_SUBJECT:
            lines.append(f"  - *+{len(notes) - DETAIL_MAX_PER_SUBJECT} more*")
    return "\n".join(lines)


def version_line_from(files: list) -> str | None:
    for f in files:
        if f["path"] == "version" and f.get("patch"):
            o = [l[1:] for l in f["patch"].splitlines() if l.startswith("-") and not l.startswith("---")]
            n = [l[1:] for l in f["patch"].splitlines() if l.startswith("+") and not l.startswith("+++")]
            if o and n:
                return f"{o[0].strip()} -> {n[0].strip()}"
    return None


# --------------------------------------------------------------------------- #
# BR report with penalty ranges (needs the full wpcost file, downloaded once) #
# --------------------------------------------------------------------------- #

BR_MODES = (("Air AB", "economicRankArcade"), ("Air RB", "economicRankHistorical"),
            ("Air SB", "economicRankSimulation"), ("Ground AB", "economicRankTankArcade"),
            ("Ground RB", "economicRankTankHistorical"), ("Ground SB", "economicRankTankSimulation"),
            ("Naval AB", "economicRankShipArcade"), ("Naval RB", "economicRankShipHistorical"),
            ("Naval SB", "economicRankShipSimulation"))
_RAW_LINES: dict = {}


def raw_lines(ref: str, path: str):
    """Text lines of a repo file at `ref` (cached; None on failure)."""
    key = (ref, path)
    if key not in _RAW_LINES:
        url = f"https://raw.githubusercontent.com/{REPO}/{ref}/{path}"
        try:
            resp = http_get(url, headers=HEADERS, timeout=RAW_TIMEOUT)
            resp.raise_for_status()
            _RAW_LINES[key] = resp.text.split("\n")
        except requests.RequestException as exc:
            print(DIM(f"    raw fetch failed: {path}@{ref[:8]} ({exc})"))
            _RAW_LINES[key] = None
    return _RAW_LINES[key]


def make_wpcost_resolver(sha: str, path: str = "char.vromfs.bin_u/config/wpcost.blkx"):
    """resolve(line_no) -> id of the top-level entry containing that line of `path`."""
    def resolve(ln: int):
        lines = raw_lines(sha, path)
        if not lines:
            return None
        for i in range(min(ln, len(lines)) - 1, -1, -1):
            m = re.match(r'^  "([^"]+)": \{', lines[i])
            if m:
                return m.group(1)
        return None
    return resolve


def _entry_span(lines: list, name: str, near: int):
    start = None
    for i in range(min(near, len(lines)) - 1, -1, -1):
        if lines[i].startswith(f'  "{name}": {{'):
            start = i
            break
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and not re.match(r"^  \}", lines[end]):
        end += 1
    return start, end


def _penalties(lines: list, start: int, end: int) -> dict:
    """{modification: addMrank} inside one wpcost entry."""
    out, mod = {}, None
    for i in range(start, end):
        m = re.match(r'^      "([^"]+)": \{', lines[i])
        if m:
            mod = m.group(1)
        m = re.match(r'^\s+"addMrank": (\d+)', lines[i])
        if m and mod:
            out[mod] = int(m.group(1))
    return out


def _br(rank: int) -> str:
    return f"{rank / 3 + 1:.1f}"


def _br_text(rank: int, pen: int) -> str:
    lo, hi = _br(rank), _br(rank + pen)
    return lo if pen <= 0 else f"{lo} - {hi}"


def br_report(files: list, sha: str, parent_sha: str | None) -> dict:
    """BR changes per game mode incl. penalty ranges, plus penalty changes per vehicle:
    {"modes": {mode: [(vehicle_id, old_text, new_text)]}, "penalties": {vehicle_id: [(mod, old, new)]}}
    Range upper bound = base BR + the largest addMrank (1 mrank = 1/3 BR) — an assumption that
    matches the dev-server announcements."""
    wf = next((f for f in files if WPCOST_PATH_RE.search(f["path"]) and f.get("patch")), None)
    if not wf:
        return {}
    lines = raw_lines(sha, wf["path"])
    if not lines:
        return {}
    old_rank: dict = {}      # (entry, key) -> int
    old_pen: dict = {}       # (entry, mod) -> int | None (None = did not exist)
    new_pen_seen: dict = {}
    touched: dict = {}       # entry -> line number near which it lives
    ln, mod_ctx = 0, None
    for line in wf["patch"].splitlines():
        if line.startswith("@@"):
            hm = re.search(r"\+(\d+)", line)
            ln = int(hm.group(1)) - 1 if hm else 0
            mod_ctx = None
            continue
        if not line or line[0] not in "+- ":
            continue
        sign, body = line[0], line[1:]
        if sign != "-":
            ln += 1
        mm = re.match(r'^      "([^"]+)": \{', body)
        if mm:
            mod_ctx = mm.group(1)
            continue
        mr = re.match(r'^    "(economicRank\w*)": (\d+)', body)
        ma = re.match(r'^\s+"addMrank": (\d+)', body)
        if not (mr or ma):
            continue
        entry = make_wpcost_resolver(sha)(max(ln, 1))
        if not entry:
            continue
        touched.setdefault(entry, max(ln, 1))
        if mr and sign == "-":
            old_rank[(entry, mr.group(1))] = int(mr.group(2))
        if ma and mod_ctx:
            if sign == "-":
                old_pen[(entry, mod_ctx)] = int(ma.group(1))
            else:
                old_pen.setdefault((entry, mod_ctx), None)
    modes: dict = {}
    pens: dict = {}
    for entry, near in touched.items():
        span = _entry_span(lines, entry, near)
        if not span:
            continue
        start, end = span
        new_pens = _penalties(lines, start, end)
        old_pens = dict(new_pens)
        for (e, mod), v in old_pen.items():
            if e != entry:
                continue
            if v is None:
                old_pens.pop(mod, None)
            else:
                old_pens[mod] = v
        for mod in sorted(set(new_pens) | set(old_pens)):
            if new_pens.get(mod) != old_pens.get(mod):
                pens.setdefault(entry, []).append((mod, old_pens.get(mod), new_pens.get(mod)))
        pen_new = max(new_pens.values(), default=0)
        pen_old = max(old_pens.values(), default=0)
        for label, key in BR_MODES:
            nm = next((re.match(r'^\s+"%s": (\d+)' % key, lines[i]) for i in range(start, end)
                       if re.match(r'^\s+"%s": (\d+)' % key, lines[i])), None)
            if not nm:
                continue
            new_r = int(nm.group(1))
            old_r = old_rank.get((entry, key), new_r)
            o, n = _br_text(old_r, pen_old), _br_text(new_r, pen_new)
            if o != n:
                modes.setdefault(label, []).append((entry, o, n))
    if not modes and not pens:
        return {}
    return {"modes": modes, "penalties": pens}


def format_br_report(rep: dict, names: dict | None = None, mod_names: dict | None = None) -> list:
    """Nested bullet lines like the dev-server announcements."""
    names, mod_names = names or {}, mod_names or {}
    nm = lambda e: names.get(e) or _pretty_id(e)
    out = []
    if rep.get("modes"):
        out.append("- **BR changes**:")
        # per mode: vehicles sharing the same old -> new are listed together; modes with the
        # exact same result (Ground AB / Ground RB) are merged, like the dev-server posts do
        by_mode: dict = {}
        for label, _ in BR_MODES:
            items = rep["modes"].get(label)
            if not items:
                continue
            groups: dict = {}
            for e, o, n in items:
                groups.setdefault((o, n), []).append(nm(e))
            by_mode[label] = groups
        done: set = set()
        for label, groups in by_mode.items():
            if label in done:
                continue
            same = [l for l, g in by_mode.items() if g == groups]
            done.update(same)
            out.append(f"  - {' / '.join(same)}:")
            for (o, n), vehicles in groups.items():
                out.append(f"    - **{', '.join(vehicles)}**: {o} -> {n}")
    if rep.get("penalties"):
        out.append("- **BR penalties**:")
        # vehicles with the identical list of penalties share one entry
        groups = {}
        for e, lst in rep["penalties"].items():
            lines = []
            for mod, o, n in lst:
                label = mod_names.get(mod) or mod
                if o is None:
                    lines.append(f"added: {label} +{n / 3:.1f}")
                elif n is None:
                    lines.append(f"removed: {label} (was +{o / 3:.1f})")
                else:
                    lines.append(f"{label}: +{o / 3:.1f} -> +{n / 3:.1f}")
            groups.setdefault(tuple(lines), []).append(nm(e))
        for lines, vehicles in groups.items():
            out.append(f"  - **{', '.join(vehicles)}**:")
            out.extend(f"    - {l}" for l in lines)
    return out


def build_shop_details(files: list, parent_sha: str | None, sha: str) -> dict:
    """Parsed wpcost/shop changes of a commit: from the GitHub patch, or (when GitHub omits the
    patch of a huge diff) by comparing the raw files at the commit and at its parent."""
    patches = {f["path"]: f["patch"] for f in files if f.get("patch")}
    shop_details = extract_shop_details(patches, make_wpcost_resolver(sha))
    if parent_sha:
        for f in files:
            p = f["path"]
            if (WPCOST_PATH_RE.search(p) and f["status"] == "modified"
                    and not f.get("patch") and p not in shop_details):
                print(DIM(f"  patch missing for {p.split('/')[-1]} — comparing raw files "
                          f"{parent_sha[:8]} → {sha[:8]} ..."))
                parsed = diff_wpcost_via_raw(p, parent_sha, sha)
                if parsed:
                    shop_details[p] = parsed
                else:
                    print(DIM("    raw comparison gave no result."))
    return shop_details


def dump_commit(data: dict) -> Path:
    """Save the RAW commit (message, parents, every file with status/counts/patch) as JSON, so a
    commit can be studied offline or shared. Patches are trimmed to keep the file manageable."""
    budget = DUMP_TOTAL_MAX
    files = []
    for f in data.get("files", []):
        item = {k: f.get(k) for k in ("filename", "status", "additions", "deletions", "changes",
                                       "previous_filename") if f.get(k) is not None}
        patch = f.get("patch")
        if patch:
            keep = patch[:min(DUMP_PATCH_MAX, max(budget, 0))]
            if keep:
                item["patch"] = keep
                budget -= len(keep)
            if len(keep) < len(patch):
                item["patch_truncated"] = True
        elif f.get("status") != "removed":
            item["patch_missing"] = True          # binary file, or diff too big for the GitHub API
        files.append(item)
    commit = data.get("commit") or {}
    out = {
        "sha": data.get("sha"), "url": data.get("html_url"),
        "message": commit.get("message"),
        "author": (commit.get("author") or {}).get("name"),
        "date": (commit.get("author") or {}).get("date"),
        "parents": [p.get("sha") for p in data.get("parents") or []],
        "stats": data.get("stats"),
        "files_listed": len(files), "files_list_truncated": len(files) >= FILES_PER_PAGE * FILES_MAX_PAGES,
        "files": files,
    }
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    path = DUMP_DIR / f"{str(data.get('sha'))[:8]}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def analyze_commit(ref: str, dump: bool = False, discord_enabled: bool = False,
                   download_enabled: bool = False) -> int:
    """Analyse ONE commit on demand (sha, short sha or github commit URL). Does not touch the
    watcher's state, so it never causes or hides an automatic alert."""
    m = re.search(r"[0-9a-f]{7,40}", ref.lower())
    if not m:
        print(RED(f"Not a commit sha/URL: {ref}"))
        return 1
    data = fetch_commit_full(m.group(0))
    files, truncated, parent_sha = commit_files(data)
    if files is None:
        print(RED("Could not download that commit (wrong sha, rate limit, network?)."))
        return 1
    c = data["commit"]
    commit = {"sha": data["sha"], "message": (c.get("message") or "").splitlines()[0][:200] if c.get("message") else "",
              "author": (c.get("author") or {}).get("name", "unknown"),
              "date": (c.get("author") or {}).get("date", ""), "url": data.get("html_url", "")}
    shop_details = build_shop_details(files, parent_sha, commit["sha"])
    found = normalize_categories(classify_changes(files))
    details = detail_notes(files, commit["sha"], parent_sha=parent_sha)
    if found or details:
        changed_images, vehicles, big_deals = render_alert(commit, found, shop_details)
        if details:
            print(BOLD(YELLOW("\n🔬 DETAILED ANALYSIS (copy/paste ready)")))
            print(format_detail_markdown(details, version_line_from(files)))
            print()
        if download_enabled and changed_images:
            ok, failed = download_images(commit["sha"], changed_images)
            print(DIM(f"  ⬇ {ok} image(s) saved, {failed} failed."))
        if discord_enabled:
            if DISCORD_WEBHOOK_URL:
                send_discord_alert(commit, found, vehicles, big_deals, truncated,
                                   collect_attachments(commit["sha"]), shop_details, details)
            else:
                print(YELLOW("  ⚠ no webhook configured — Discord skipped."))
    elif files and all(f["path"] == "version" for f in files):
        print(DIM(f"commit {commit['sha'][:8]}: version bump only — "
                  f"{version_line_from(files) or 'no content change'} (no alert)."))
    else:
        print(DIM(f"commit {commit['sha'][:8]}: {len(files)} files, nothing matched the watched patterns."))
    print(DIM(f"{len(files)} files in this commit" + (" (list truncated at 3000 by GitHub)" if truncated else "")))
    if dump:
        path = dump_commit(data)
        print(GREEN(f"Raw commit saved: {path} ({path.stat().st_size // 1024} KB)"))
    return 0


def poll_once(download_enabled: bool = True, discord_enabled: bool = True,
               forget_ledger: bool = False) -> int:
    state = load_state()
    if forget_ledger:
        state["alerted"] = []
    last_sha = state.get("last_sha")
    alerted_ledger: list = list(state.get("alerted", []))
    alerted = set(alerted_ledger)

    commits = fetch_recent_commits(per_page=FETCH_DEPTH)
    if commits is None:
        print(RED("Could not list commits — state NOT updated, retry next cycle."))
        return 0

    if last_sha is None:
        save_state(commits[0]["sha"], alerted_ledger)
        print(DIM(f"First run: anchored at {commits[0]['sha'][:8]} ({len(commits)} recent commits seen)."))
        return 0

    # Walk NEWEST-FIRST and stop at the anchor. Everything ABOVE the
    # anchor (i.e. newer) is new. The old reversed() walk collected commits
    # OLDER than the anchor — pushing the anchor backwards every run until
    # it fell out of the window and the watcher went blind.
    new_commits = []
    anchor_found = False
    for c in commits:
        if c["sha"] == last_sha:
            anchor_found = True
            break
        new_commits.append(c)

    if not anchor_found:
        # Anchor older than the window: treat the whole window as new.
        print(YELLOW(f"  ⚠ anchor {last_sha[:8]} older than the {len(commits)}-commit window — "
                     f"processing all of them (some may predate it)."))

    if not new_commits:
        print(DIM("No new commits."))
        return 0

    # Chronological order (oldest first) so alerts arrive in sequence.
    new_commits.reverse()

    print(BOLD(f"\n{'=' * 60}"))
    print(BOLD(f"{len(new_commits)} new commit(s) found in {REPO}"))
    print(BOLD("=" * 60))

    alerts = 0
    total_downloaded = 0
    aborted = False
    for commit in new_commits:
        # ---- Anti-duplicate: skip commits already sent to Discord ----
        if commit["sha"] in alerted:
            print(DIM(f"  commit {commit['sha'][:8]}: already alerted before — skipped (dedup ledger)."))
            continue

        files, truncated, parent_sha = fetch_commit_details(commit["sha"])
        if files is None:
            # API failure (e.g. rate limit): stop here and DO NOT advance the
            # anchor, otherwise these commits would be skipped forever.
            # The ledger is still persisted below so already-sent commits
            # won't duplicate on the retry.
            print(RED(f"  API failure at commit {commit['sha'][:8]} — stopping; "
                      f"anchor kept at {last_sha[:8]}, these commits will be retried next cycle."))
            aborted = True
            break
        shop_details = build_shop_details(files, parent_sha, commit["sha"])

        found = normalize_categories(classify_changes(files))
        # details are computed for EVERY commit: a text-only / settings-only commit has no
        # watched-pattern match but still deserves an alert (e.g. game_settings, decals, event texts)
        details = detail_notes(files, commit["sha"], parent_sha=parent_sha)
        if found or details:
            if truncated:
                print(DIM("  ⚠ file list truncated by GitHub API at 3000 files — major update, partially analyzed"))
            changed_images, vehicles, big_deals = render_alert(commit, found, shop_details)

            if download_enabled and changed_images:
                print(DIM(f"  ⬇ downloading {len(changed_images)} changed image(s) to {PICS_DIR / commit['sha'][:8]} ..."))
                ok, failed = download_images(commit["sha"], changed_images)
                total_downloaded += ok
                if failed:
                    print(DIM(f"    {failed} download(s) failed."))

            if discord_enabled:
                if DISCORD_WEBHOOK_URL:
                    # Attach from the local folder: covers files downloaded
                    # now AND images already present from earlier runs.
                    attachments = collect_attachments(commit["sha"])
                    if attachments:
                        print(DIM(f"    attaching {len(attachments)} image(s): " +
                                  ", ".join(p.name for p in attachments)))
                    elif changed_images:
                        print(DIM("    no displayable image to attach (DDS files don't render in Discord)"))
                    print(DIM("  → sending to Discord..."))
                    if send_discord_alert(commit, found, vehicles, big_deals, truncated, attachments,
                                          shop_details, details):
                        # Sent successfully -> record in the ledger so a future
                        # replay never re-sends this commit.
                        alerted_ledger.append(commit["sha"])
                else:
                    print(YELLOW("  ⚠ DATAMINE_DISCORD_WEBHOOK_URL not set — Discord alert skipped."))
            alerts += 1
        else:
            note = " (list truncated — may hide content)" if truncated else ""
            print(DIM(f"  commit {commit['sha'][:8]}: {len(files)} files{note}, nothing interesting."))

    # Persist: anchor advances only if the run completed, but the ledger is
    # saved either way (dup protection must survive aborted runs).
    if not aborted:
        # new_commits is oldest-first: [-1] is the NEWEST processed commit.
        save_state(new_commits[-1]["sha"], alerted_ledger)
        print(DIM(f"\n{alerts} alert(s) displayed this cycle."))
        if total_downloaded:
            print(GREEN(f"⬇ {total_downloaded} image(s) confirmed under {PICS_DIR}"))
    else:
        save_state(last_sha, alerted_ledger)
        print(DIM(f"\nRun interrupted before the end — {alerts} alert(s) shown, "
                  f"remaining commits will be picked up next run (no duplicates)."))
    return alerts


# --------------------------------------------------------------------------- #
# Cron integration                                                            #
# --------------------------------------------------------------------------- #

CRON_MARK = "# wt_datamine_watch (managed by --install-cron)"
CRON_LOG = Path(os.getenv("DATAMINE_CRON_LOG", STATE_DIR / "watch.log"))
CRON_LOG_MAX = 2 * 1024 * 1024       # rotated to .1 beyond this size
CRON_LOCK = STATE_FILE.with_suffix(".lock")


def _crontab_read() -> str:
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    # "no crontab for user" exits 1 with an empty stdout: treat as an empty crontab
    return r.stdout if r.returncode == 0 else ""


def _crontab_write(text: str) -> bool:
    r = subprocess.run(["crontab", "-"], input=text, capture_output=True, text=True)
    if r.returncode != 0:
        print(RED(f"crontab failed: {r.stderr.strip() or r.returncode}"))
    return r.returncode == 0


def _cron_schedule(minutes: int) -> str:
    if 1 <= minutes <= 59:
        return f"*/{minutes} * * * *"
    if minutes % 60 == 0 and 60 <= minutes <= 1440:
        return "0 * * * *" if minutes == 60 else f"0 */{minutes // 60} * * *" if minutes < 1440 else "0 0 * * *"
    raise ValueError("interval must be 1-59 minutes, or a multiple of 60 up to 1440")


def cron_install(minutes: int) -> int:
    import shlex
    try:
        schedule = _cron_schedule(minutes)
    except ValueError as e:
        print(RED(str(e)))
        return 2
    CRON_LOG.parent.mkdir(parents=True, exist_ok=True)
    line = (f"{schedule} {shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} --cron "
            f">> {shlex.quote(str(CRON_LOG))} 2>&1 {CRON_MARK}")
    kept = [l for l in _crontab_read().splitlines() if CRON_MARK not in l]   # replaces a previous entry
    if not _crontab_write("\n".join(kept + [line]) + "\n"):
        return 1
    print(GREEN("Cron entry installed:"))
    print(f"  {line}")
    print(DIM(f"Log: {CRON_LOG}"))
    if not (os.getenv("GITHUB_TOKEN") and (os.getenv("DATAMINE_DISCORD_WEBHOOK_URL")
                                           or os.getenv("DISCORD_WEBHOOK_URL"))):
        print(YELLOW("Reminder: cron has no shell environment — put GITHUB_TOKEN and the webhook in "
                     f"{CONFIG_DIR / '.env'} (or ~/.env), they are read from there."))
    return 0


def cron_uninstall() -> int:
    lines = _crontab_read().splitlines()
    kept = [l for l in lines if CRON_MARK not in l]
    if len(kept) == len(lines):
        print(DIM("No datamine cron entry found."))
        return 0
    if not _crontab_write(("\n".join(kept) + "\n") if kept else ""):
        return 1
    print(GREEN("Cron entry removed."))
    return 0


def cron_status() -> int:
    entry = [l for l in _crontab_read().splitlines() if CRON_MARK in l]
    print(GREEN("Cron entry: installed") if entry else YELLOW("Cron entry: not installed"))
    for l in entry:
        print(f"  {l}")
    if CRON_LOG.exists():
        age = int(time.time() - CRON_LOG.stat().st_mtime)
        print(DIM(f"Log: {CRON_LOG} (last write {age // 60} min ago, {CRON_LOG.stat().st_size // 1024} KB)"))
    return 0


def cron_run(args) -> int:
    """One poll, safe to schedule: exits quietly if the previous run is still going (a big
    update commit can take longer than the interval) and logs a timestamped line."""
    import fcntl
    import traceback
    CRON_LOCK.parent.mkdir(parents=True, exist_ok=True)
    lock = open(CRON_LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] previous run still active — skipped")
        return 0
    try:
        if CRON_LOG.exists() and CRON_LOG.stat().st_size > CRON_LOG_MAX:
            CRON_LOG.replace(CRON_LOG.with_suffix(CRON_LOG.suffix + ".1"))
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] cron poll")
        poll_once(download_enabled=not args.no_download, discord_enabled=not args.terminal_only,
                  forget_ledger=args.forget_ledger)
        return 0
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        lock.close()


def main() -> None:
    migrate_legacy_paths()
    parser = argparse.ArgumentParser(description="War Thunder datamine repo watcher (terminal + Discord)")
    parser.add_argument("--version", action="version", version=f"wt-datamines-auto-analyzer {__version__}")
    parser.add_argument("--loop", action="store_true", help="run continuously")
    parser.add_argument("--cron", action="store_true",
                        help="single poll for cron: locked against overlapping runs, timestamped, errors logged")
    parser.add_argument("--install-cron", nargs="?", const=15, type=int, metavar="MINUTES",
                        help="add/replace the crontab entry (default every 15 min; 1-59, or 60/120/... up to 1440)")
    parser.add_argument("--uninstall-cron", action="store_true", help="remove the crontab entry")
    parser.add_argument("--cron-status", action="store_true", help="show the crontab entry and the log state")
    parser.add_argument("--no-download", action="store_true", help="do not download new images locally")
    parser.add_argument("--terminal-only", action="store_true", help="skip Discord webhook")
    parser.add_argument("--commit", metavar="SHA_OR_URL",
                        help="analyse ONE commit now (terminal), without touching the watcher state")
    parser.add_argument("--dump", action="store_true",
                        help="with --commit: also save the raw commit JSON in DATAMINE_DUMP_DIR")
    parser.add_argument("--discord", action="store_true", help="with --commit: also post to Discord")
    parser.add_argument("--test-discord", action="store_true",
                        help="post a sample message (all categories + an image) to the webhook, then exit")
    parser.add_argument("--forget-ledger", action="store_true",
                        help="clear the dedup ledger (next run re-sends everything it sees)")
    args = parser.parse_args()

    if args.install_cron is not None:
        sys.exit(cron_install(args.install_cron))
    if args.uninstall_cron:
        sys.exit(cron_uninstall())
    if args.cron_status:
        sys.exit(cron_status())

    global DISCORD_WEBHOOK_URL
    # Fall back to the webhook of the main pipeline if the dedicated one is absent.
    DISCORD_WEBHOOK_URL = os.getenv("DATAMINE_DISCORD_WEBHOOK_URL") or os.getenv("DISCORD_WEBHOOK_URL", "")

    print(PURPLE(BOLD(f"WT Datamine Watch — watching {REPO}")))
    if not args.no_download:
        print(DIM(f"Changed images will be saved to {PICS_DIR} (--no-download to disable)"))
    if args.terminal_only:
        print(DIM("Discord: disabled (--terminal-only)"))
    elif DISCORD_WEBHOOK_URL:
        print(DIM("Discord: webhook active"))
    else:
        print(YELLOW("Discord: no webhook configured (add DATAMINE_DISCORD_WEBHOOK_URL to your .env)"))
    if os.getenv("GITHUB_TOKEN"):
        print(GREEN("GitHub token: active"))
    else:
        print(YELLOW("No GITHUB_TOKEN set — anonymous limit is 60 req/h; a backlog run can burn it. "
                     "Strongly recommended: export GITHUB_TOKEN=ghp_xxx"))

    if args.test_discord:
        sys.exit(0 if send_discord_test() else 1)

    if args.commit:
        sys.exit(analyze_commit(args.commit, dump=args.dump, discord_enabled=args.discord,
                                download_enabled=not args.no_download))

    if args.cron:
        sys.exit(cron_run(args))

    if args.loop:
        while True:
            poll_once(download_enabled=not args.no_download, discord_enabled=not args.terminal_only,
                      forget_ledger=args.forget_ledger)
            args.forget_ledger = False  # only the first iteration forgets
            print(DIM(f"Sleeping {POLL_INTERVAL}s... (Ctrl+C to stop)"))
            time.sleep(POLL_INTERVAL)
    else:
        poll_once(download_enabled=not args.no_download, discord_enabled=not args.terminal_only,
                  forget_ledger=args.forget_ledger)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(DIM("\nStopped by user."))
