<div align="center">

<img src="packaging/icons/128x128/io.github.pixtolero.WtDataminesAutoAnalyzer.png" width="96" alt="">

# WT Datamines Auto Analyzer

**Know what changed in War Thunder before the patch notes do.**

[![Tests](https://github.com/pixtolero/wt-datamines-auto-analyzer/actions/workflows/tests.yml/badge.svg)](https://github.com/pixtolero/wt-datamines-auto-analyzer/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/pixtolero/wt-datamines-auto-analyzer)](https://github.com/pixtolero/wt-datamines-auto-analyzer/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Linux](https://img.shields.io/badge/platform-Linux-informational)

</div>

The [War Thunder datamine](https://github.com/gszabi99/War-Thunder-Datamine) is a commit every few hours, some of them with thousands of changed files. This tool reads each commit for you and turns it into a short, readable summary: new vehicles with their tier, BR and release date, BR changes and penalties, weapon and flight-model tweaks, events, decals, missions, sounds and images. It shows it in a desktop app, in the terminal, and on **Discord**, and it can run quietly in the background and notify you as soon as something notable lands.

> ⚠️ Not affiliated with, or endorsed by, Gaijin Entertainment. The analysis is automatic and heuristic, so it can miss or misword things: treat it as a quick overview, not as an official source.

![Main window: new vehicles detected in a commit](screenshots/new-vehicles.png)

## What it tells you

Real lines produced from recent commits (the app shows them in the language of your interface):

```text
🆕 F-16CM [USA], F-16CM [GER], F-16CM [GBR], F-16CM [FRA], F-16CM [SWE], F-16CM [ITA] — tier VIII · BR AB 13.7 / RB 14.0 / SB 14.0 · release 2023-09-19
📈 BR penalties: AIM-120C +0.3 (F/A-18E, F/A-18F, Typhoon FGR.4, F-2000A, EF-2000); AIM-9X-2 +0.3 → +0.7 (F/A-18E, F/A-18F)
🚙 Max speed changed (gear ratios): MR-VP, NKL-26, NKL-26-42 — forward ≈ +16.5%, reverse ≈ +66.7%
🛰️ GNSS launching disabled: 6 weapons (RGM-84D, 3M24, 4K40, +3)
👁️ Visual detection changed: base range for a 0 m target 4000 → 9000 m (+125%), below-horizon multiplier 3.2 / 4 → 2.2
🛡️ Chaff added to the countermeasure launchers of ☢F-16CM
🚀 Weapons rebalanced: 29 weapons (NOMADS SAM, AIM-9X SAM, 127mm Iris T, +26): rangeBand2: 9000 → 9500 (+6%); gateWidth: 0.25 → 0.65 (+160%)
🎯 Nuclear Escalation: time to lose instant detection removed (was 10 s)
```

Every commit starts with this *Highlights* block; the full, categorised details (with +/−/≠ tags on every change) follow, and nothing is cut, even for a major update with thousands of sections.

## Why you might want it

- **You don't read raw diffs.** Identical changes are grouped ("29 weapons with the same change"), ids become in-game names, and the noise (version bumps, shuffled files) is filtered out.
- **It reaches you.** Desktop notifications, a system-tray icon, and Discord alerts (highlights only, one coloured embed per category, with the images of new vehicles) for you or for your squadron / community server.
- **It speaks your language.** The interface and the highlights are in English, French, German, Italian, Spanish and Russian.
- **It stays out of the way.** Close the window and it keeps checking; each commit is alerted only once, whether you use the app, the command line or cron.
- **It is checked against real data.** The test suite replays real commits (a 37-vehicle update, for example) and fails if a highlight regresses.

## Features

- **Commit analysis** into readable, colour-coded sections, with changed files grouped by category.
- **Highlights** for new vehicles (tier, BR, premium, event, release date), BR changes and penalties, shop and marketplace visibility, weapons, flight models, sensors, loadouts, modifications, events, decals, titles, medals, profile backgrounds, banners, missions, sounds and camouflages.
- **Images**: changed images are downloaded and shown as thumbnails; new ones are linked in the report and can be attached to Discord alerts.
- **Game versions** in the sidebar: current *dev* (datamine), *WiP live* and *regular live* ([War-Thunder-Live-Version](https://github.com/gszabi99/War-Thunder-Live-Version)).
- **Discord alerts**: send any analysis to a webhook, or let new notable commits go out automatically.
- **Analyse any commit**: paste a SHA or a commit URL. A button analyses the shown commit again (`Ctrl+Shift+R`), for instance after an update of the app.
- **Keyboard shortcuts**: `Ctrl+R` check for new commits, `Ctrl+F` search, `Ctrl+Q` quit.
- **Search** in the displayed commit (`Ctrl+F`), **copy as Markdown**, **open on GitHub**, filter out commits with nothing notable.
- **Command line**: the same engine as a terminal tool (`--loop`, cron entry, one-shot `--commit`).

| | |
|---|---|
| ![Commit details with images](screenshots/commit-details.png) | ![Preferences](screenshots/preferences.png) |

## How it works

1. **Watch** — the app polls the datamine repository for new commits. The interval is set with `DATAMINE_POLL_INTERVAL` (900 seconds by default), and adding a GitHub token raises the rate limit.
2. **Analyse** — changed files are grouped by category: vehicles, BR, weapons, flight models, events, decals, sounds and images, with internal ids turned into readable names.
3. **Summarise** — each commit starts with a *Highlights* block covering new vehicles (tier, BR and release date), BR penalties and notable tweaks, followed by the full categorised details with nothing cut.
4. **Notify** — results reach you in the desktop app, the terminal, Discord, a desktop notification or the system tray, and each commit is alerted only once.

## Quick start

Download the package for your distribution from the [latest release](https://github.com/pixtolero/wt-datamines-auto-analyzer/releases/latest) and install it:

```bash
sudo apt install ./wt-datamines-auto-analyzer_*_all.deb          # Debian, Ubuntu, Mint
sudo dnf install ./wt-datamines-auto-analyzer-*.noarch.rpm       # Fedora
sudo pacman -U ./wt-datamines-auto-analyzer-*-any.pkg.tar.zst    # Arch, CachyOS, Manjaro
nix run github:pixtolero/wt-datamines-auto-analyzer              # Nix, no install
```

Then open **WT Datamines Auto Analyzer** from your application menu. Add a free [GitHub token](#reference) in the Preferences if you can (it raises the API limit from 60 to 5000 requests/hour) and, optionally, a Discord webhook. Flatpak, source install and details are below.

## Install (all options)

Requirements: Python 3.10+, GTK 4 and **libadwaita 1.5+** (for the About dialog), and `requests`. The packages below pull them in for you.

Every [release](https://github.com/pixtolero/wt-datamines-auto-analyzer/releases/latest) carries ready-made packages. Pick the one for your distribution:

### Debian, Ubuntu, Linux Mint (.deb)

```bash
sudo apt install ./wt-datamines-auto-analyzer_X.Y.Z_all.deb
```

### Fedora (.rpm)

```bash
sudo dnf install ./wt-datamines-auto-analyzer-X.Y.Z-1.*.noarch.rpm
```

### Arch Linux, CachyOS, Manjaro, EndeavourOS (.pkg.tar.zst)

```bash
sudo pacman -U ./wt-datamines-auto-analyzer-X.Y.Z-1-any.pkg.tar.zst
```

Or build it yourself from the repository: `cd packaging/arch && makepkg -si` (the `PKGBUILD` downloads the tagged release).

### NixOS / Nix (flake)

```bash
nix run github:pixtolero/wt-datamines-auto-analyzer              # try it without installing
nix profile install github:pixtolero/wt-datamines-auto-analyzer  # install for your user
```

On NixOS, add the flake as an input and put its package in your configuration:

```nix
# flake.nix
inputs.wt-datamines-auto-analyzer.url = "github:pixtolero/wt-datamines-auto-analyzer";

# configuration.nix
environment.systemPackages = [ inputs.wt-datamines-auto-analyzer.packages.${pkgs.system}.default ];
```

There is also an `overlays.default` overlay. Without flakes: `nix-build` in a clone of the repository.

### Flatpak (any distribution)

```bash
flatpak install --user ./wt-datamines-auto-analyzer.flatpak
flatpak run io.github.pixtolero.WtDataminesAutoAnalyzer
```

The Flatpak has no `git` (large commits are analysed through the GitHub API instead) and *Start at login* does not work inside the sandbox yet.

### From the source (any distribution)

1. Install the dependencies (system packages only, no pip):

```bash
# Fedora
sudo dnf install python3-gobject gtk4 libadwaita python3-requests

# Debian / Ubuntu
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-requests

# Arch / CachyOS
sudo pacman -S python-gobject gtk4 libadwaita python-requests
```

2. Install the app:

```bash
git clone https://github.com/pixtolero/wt-datamines-auto-analyzer.git
cd wt-datamines-auto-analyzer
./install.sh
```

The install is **per-user: no sudo, nothing outside your home directory**. It adds:

| What | Where |
|---|---|
| The Python modules (engine, GUI, tray, translations) | `~/.local/share/wt-datamines-auto-analyzer/` |
| GUI launcher (`wt-datamines-auto-analyzer`) | `~/.local/bin/` |
| Command-line launcher (`wt-datamines-watch`) | `~/.local/bin/` |
| Menu entry ("WT Datamines Auto Analyzer") | `~/.local/share/applications/io.github.pixtolero.WtDataminesAutoAnalyzer.desktop` |
| Icon (48 to 512 px) | `~/.local/share/icons/hicolor/<size>/apps/` |

(`$XDG_DATA_HOME` and `$XDG_BIN_HOME` are honored if set.) The script warns if GTK4 / libadwaita / requests are missing, but installs anyway. To **update**, `git pull` and run `./install.sh` again.

For a **system-wide install** (or to build a package): `sudo ./install.sh --prefix /usr` puts the launchers in `/usr/bin`, the scripts in `/usr/share/wt-datamines-auto-analyzer/`, the menu entry in `/usr/share/applications/` and the icons in `/usr/share/icons/hicolor/`. With `DESTDIR=pkgroot ./install.sh --prefix /usr` the files are staged under `pkgroot/` instead. Use the same `--prefix` with `--uninstall`.

**Install it, don't just run it from the folder, if you want notifications:** desktop environments tie notifications and the app icon to the installed menu entry. Emojis in the highlights need an emoji font, e.g. `noto-fonts-emoji`. The command-line tool only needs Python and `requests`.

### Run without installing

Keep the `.py` files together in the same folder (`wt_datamine_gui.py` imports the engine, the tray and the `i18n_*.py` translations) and run:

```bash
python3 wt_datamine_gui.py
```

## Running in the background

- **Closing the window keeps the app running** and checking for new commits (setting *Keep running when the window is closed*, on by default). The first time, a notification tells you how to quit for good.
- Menu → **Run in background** hides the window on purpose; menu → **Quit** (or `Ctrl+Q`) exits completely.
- **Bring the window back** by launching the app again from your menu, or by clicking a notification (it opens the commit directly). There is also a **system-tray icon** (see below).
- **Start at login (hidden)** adds an autostart entry that launches `wt-datamines-auto-analyzer --background`. You can also start it that way by hand, or from the *Start in the background* action of the menu entry.
- **Notifications** can be set to *Off*, *New vehicles only*, *Notable commits* (default) or *Every commit*, with a test button in the preferences. Notifications for commits with new vehicles are high priority and list the vehicle names.
- **System-tray icon**: left-click shows the window; right-click gives a menu with *Show window*, *Check for new commits* and *Quit*. It uses the StatusNotifierItem protocol (KDE Plasma, Cinnamon, XFCE, Waybar, ...); on GNOME you need the *AppIndicator and KStatusNotifierItem Support* extension. If your desktop has no tray, nothing is shown and everything else works as before. The icon is monochrome (it follows the panel colours) and needs the app to be installed (`./install.sh`) so it is found by name. *Run in the background* and *Start at login* are in Preferences.
- The *Pause* button in the sidebar suspends watching altogether.

## Using it

### GUI

Launch **WT Datamines Auto Analyzer** from your application menu, or run `wt-datamines-auto-analyzer`. From a source checkout: `python3 wt_datamine_gui.py`.

- Pick a commit in the sidebar. Badges show its content (`NEW 2` = new vehicles, `5 sections`, `VERSION` for version-only commits).
- 🔍 analyses any commit by SHA or URL, ⟳ refreshes now, ⏸ pauses watching.
- **Discord** sends the current analysis to your webhook, the clipboard button copies it as Markdown, the browser button opens the commit on GitHub.

### Command line

```bash
wt-datamines-watch                          # single poll (ideal for cron)
wt-datamines-watch --loop                   # continuous mode, polls every DATAMINE_POLL_INTERVAL seconds
wt-datamines-watch --commit <sha|url>       # analyse ONE commit now (add --dump to save it, --discord to post it)
wt-datamines-watch --terminal-only          # skip the Discord webhook
wt-datamines-watch --install-cron [MIN]     # add a crontab entry (default every 15 min); see also --cron-status, --uninstall-cron
wt-datamines-watch --forget-ledger          # reset the "already alerted" ledger
wt-datamines-watch --help                   # all options
```

## Reference

<details>
<summary><b>Configuration and environment variables</b></summary>

The GUI saves its settings in `~/.config/wt-datamines/config.json` (language, sync interval, notifications, background, your Discord webhook). The file is restricted to your user because it can hold the webhook URL. These settings win over the environment variables below for the GUI; the command line only reads the environment.

| Env var | Default | Meaning |
|---|---|---|
| `GITHUB_TOKEN` | *(none)* | **Strongly recommended**: raises the GitHub API limit from 60 to 5000 requests/hour. A version-bump backlog can burn the anonymous limit in one run. |
| `DATAMINE_DISCORD_WEBHOOK_URL` | *(none)* | Discord webhook for alerts (`DISCORD_WEBHOOK_URL` also works). In the GUI you can set your own in Preferences instead. |
| `DATAMINE_DISCORD_HIGHLIGHTS_ONLY` | *(off)* | `1` sends only the highlights to Discord: all of them, as text in one coloured embed per category (new vehicles, BR changes, pre-orders, vehicle models, events, skins, sounds…), split over several messages when Discord's limits require it, then the relevant images (a commit without any highlight sends nothing). In the GUI: *Highlights only* in the Discord section of Preferences. |
| `DATAMINE_POLL_INTERVAL` | `900` | Seconds between polls (GUI: *Sync interval* in Preferences, minimum 1 minute). |
| `DATAMINE_STATE_FILE` | `~/.local/state/wt-datamines/last_sha.json` | Last analysed commit + "already alerted" ledger, shared by the GUI and the CLI. |
| `DATAMINE_PICS_DIR` | `~/.local/share/wt-datamines/pics` | Where changed images are downloaded (one folder per commit). |
| `DATAMINE_DUMP_DIR` | `~/.local/share/wt-datamines/dumps` | Where `--commit --dump` saves raw commits. |
| `DATAMINE_MAX_SECTIONS` | `300` | Maximum number of sections shown for a very large commit. |
| `DATAMINE_GUI_MAX_IMAGES` | `48` | Maximum thumbnails per commit in the GUI. |

Example for a terminal session (do not commit tokens or webhook URLs):

```bash
export GITHUB_TOKEN=ghp_xxx
export DATAMINE_DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
wt-datamines-auto-analyzer
```

</details>

<details>
<summary><b>Where the files go</b></summary>

The app follows the XDG base directories (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` are honoured):

| What | Where |
|---|---|
| GUI settings (language, webhook, token…) | `~/.config/wt-datamines/config.json` |
| `.env` read by the CLI (`GITHUB_TOKEN`, webhook; `~/.env` works too) | `~/.config/wt-datamines/.env` |
| Downloaded images / raw commit dumps | `~/.local/share/wt-datamines/pics/`, `…/dumps/` |
| Last analysed commit + dedup ledger, cron log | `~/.local/state/wt-datamines/last_sha.json`, `watch.log` |
| Local git clone, history of analysed commits | `~/.cache/wt-datamines/repo/`, `history.json` |

Files from older versions are moved there automatically on first launch.

</details>

<details>
<summary><b>Uninstall</b></summary>

Installed from a package:

```bash
sudo apt remove wt-datamines-auto-analyzer              # Debian, Ubuntu, Mint
sudo dnf remove wt-datamines-auto-analyzer              # Fedora
sudo pacman -R wt-datamines-auto-analyzer               # Arch, CachyOS
flatpak uninstall io.github.pixtolero.WtDataminesAutoAnalyzer   # Flatpak
nix profile remove wt-datamines-auto-analyzer           # Nix (profile install)
```

Your settings stay in `~/.config/wt-datamines` (see *Where the files go*); delete that folder too for a clean removal. Installed with `install.sh`:

```bash
./install.sh --uninstall   # removes the app, keeps your settings and state
./install.sh --purge       # removes the app AND settings, state and the autostart entry
```

If the app is still running in the background, quit it from its menu first. If you already deleted the cloned repository, remove the files by hand:

```bash
rm -rf ~/.local/share/wt-datamines-auto-analyzer ~/.local/bin/wt-datamines-auto-analyzer ~/.local/bin/wt-datamines-watch
rm -f ~/.local/share/applications/io.github.pixtolero.WtDataminesAutoAnalyzer.desktop
rm -f ~/.local/share/icons/hicolor/*/apps/io.github.pixtolero.WtDataminesAutoAnalyzer.png
rm -f ~/.config/autostart/io.github.pixtolero.WtDataminesAutoAnalyzer.desktop
rm -rf ~/.config/wt-datamines ~/.local/share/wt-datamines ~/.local/state/wt-datamines ~/.cache/wt-datamines   # optional: settings, data, state, cache
```

</details>

## Data source

- [War-Thunder-Datamine](https://github.com/gszabi99/War-Thunder-Datamine) by gszabi99: the commits analysed by this tool.
- [War-Thunder-Live-Version](https://github.com/gszabi99/War-Thunder-Live-Version) by gszabi99: the WiP live and regular live version numbers.

All the credit for the datamine itself goes to gszabi99. His hand-written analyses are also the reference this tool is measured against: its highlights are improved by comparing them with his, commit by commit.

## Contributing

Bug reports, translations and ideas are welcome: [open an issue](https://github.com/pixtolero/wt-datamines-auto-analyzer/issues). To work on the code:

```bash
python3 -m unittest discover -s tests -v
```

No network and no GTK needed. The tests check the Discord limits (10 embeds / 6000 characters per message, nothing dropped), the highlights of real big updates stored in `tests/fixtures/`, and that every UI string is translated. GitHub Actions runs them on each push and pull request, and the release workflow only publishes when they pass.

The engine is `wt_datamine_watch.py` (one `_hl_*` function per kind of highlight), the interface is `wt_datamine_gui.py` and `wt_datamine_tray.py`, and the translations live in `i18n_gui.py` and `i18n_highlights.py`.

To check your Discord webhook: `wt-datamines-watch --test-discord` (or *Preferences → Discord webhook → Send a test message*) posts a sample with every category and an image, and tells you why it failed if it did.

## Versioning and releases

[Semantic Versioning](https://semver.org/), tagged on GitHub (`v1.6.0`, …). See [CHANGELOG.md](CHANGELOG.md). The version is shown in the About window and by `wt-datamines-watch --version`.

Maintainer: bump `__version__` in `wt_datamine_watch.py`, add a `## [x.y.z]` section to `CHANGELOG.md` and push to `main`: a GitHub Action creates the tag and the release (using that changelog section as notes) and builds the packages.

## License

MIT, see [LICENSE](LICENSE).
