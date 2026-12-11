# wt-datamines-auto-analyzer

![](packaging/icons/128x128/io.github.pixtolero.WtDataminesAutoAnalyzer.png)

Automated **War Thunder datamine analyzer**: watches [gszabi99/War-Thunder-Datamine](https://github.com/gszabi99/War-Thunder-Datamine), classifies what every commit changes (new vehicles, BR, shop, missions, localization, images…), and reports it in a GTK4 / libadwaita GUI, in the terminal and on Discord. It can keep running in the background and send you a desktop notification as soon as a new commit has been analysed.

> ⚠️ Not affiliated with, or endorsed by, Gaijin Entertainment.

![Main window: new vehicles detected in a commit](screenshots/new-vehicles.png)

## Features

- **Commit analysis**: every commit is turned into readable sections instead of a raw diff, with the changed files grouped by category.
- **Highlights first**: each commit starts with a colour-coded *Highlights* block with what matters: new vehicles (tier, BR, premium, event, release date), BR changes, events, new decals / titles / medals, profile frames, trophies, art for new vehicles, reworked UI scripts. A badge in the commit list sums it up (🆕 vehicles, 📈 BR changes, ★ events and cosmetics), and notifications quote the first lines.
- **Nothing is cut**: very large commits (a major update has thousands of sections) are shown in *Part 1*, *Part 2*… tabs; sections are colour-coded by category with +/−/≠ tags on every change.
- **BR changes** (AB / RB / SB, read from `wpcost.blkx`), **shop and marketplace visibility changes**, new missions, game parameters, localization texts grouped by kind, game-code changes.
- **Images**: changed images are downloaded and shown as thumbnails (click to open); new ones are also linked in the report.
- **Game versions**: the sidebar shows the current *dev* version (datamine), the *WiP live* and the *regular live* versions ([War-Thunder-Live-Version](https://github.com/gszabi99/War-Thunder-Live-Version)).
- **Background watching & notifications**: close the window and the app keeps polling; a desktop notification is sent for each new commit (new vehicles only, notable commits, or every commit: your choice). Optional start at login, hidden.
- **Discord alerts**: optionally *highlights only* (every notable finding as text, one coloured embed per category, over several messages if needed, then the images); send any analysis to a webhook (button in the GUI), or automatically for new notable commits. Each commit is alerted only once, even if you use both the GUI and the command line (shared state file).
- **Analyse any commit**: paste a SHA or a commit URL.
- **Search** in the displayed commit (`Ctrl+F`): filters the highlights and all sections of all parts, highlighting the hits.
- **Copy as Markdown**, **open on GitHub**, filter out commits with nothing notable.
- **Preferences**: sync interval, your own Discord webhook, notifications, background mode, language.
- **i18n**: English, French, German, Italian, Spanish and Russian interface. The highlights are translated into the interface language.
- **Command line**: the same analysis engine as a terminal tool (`--loop`, cron entry, one-shot `--commit`).

| | |
|---|---|
| ![Commit details with images](screenshots/commit-details.png) | ![Preferences](screenshots/preferences.png) |

## Installation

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
| The three Python scripts | `~/.local/share/wt-datamines-auto-analyzer/` |
| GUI launcher (`wt-datamines-auto-analyzer`) | `~/.local/bin/` |
| Command-line launcher (`wt-datamines-watch`) | `~/.local/bin/` |
| Menu entry ("WT Datamines Auto Analyzer") | `~/.local/share/applications/io.github.pixtolero.WtDataminesAutoAnalyzer.desktop` |
| Icon (48 to 512 px) | `~/.local/share/icons/hicolor/<size>/apps/` |

(`$XDG_DATA_HOME` and `$XDG_BIN_HOME` are honored if set.) The script warns if GTK4 / libadwaita / requests are missing, but installs anyway. To **update**, `git pull` and run `./install.sh` again.

For a **system-wide install** (or to build a package): `sudo ./install.sh --prefix /usr` puts the launchers in `/usr/bin`, the scripts in `/usr/share/wt-datamines-auto-analyzer/`, the menu entry in `/usr/share/applications/` and the icons in `/usr/share/icons/hicolor/`. With `DESTDIR=pkgroot ./install.sh --prefix /usr` the files are staged under `pkgroot/` instead. Use the same `--prefix` with `--uninstall`.

**Install it, don't just run it from the folder, if you want notifications:** desktop environments tie notifications and the app icon to the installed menu entry. Emojis in the highlights need an emoji font, e.g. `noto-fonts-emoji`. The command-line tool only needs Python and `requests`.

### Run without installing

Keep the scripts in the same folder (`wt_datamine_gui.py` imports `wt_datamine_watch.py` and `wt_datamine_tray.py`) and run:

```bash
python3 wt_datamine_gui.py
```

## Background mode and notifications

- **Closing the window keeps the app running** and checking for new commits (setting *Keep running when the window is closed*, on by default). The first time, a notification tells you how to quit for good.
- Menu → **Run in background** hides the window on purpose; menu → **Quit** (or `Ctrl+Q`) exits completely.
- **Bring the window back** by launching the app again from your menu, or by clicking a notification (it opens the commit directly). There is also a **system-tray icon** (see below).
- **Start at login (hidden)** adds an autostart entry that launches `wt-datamines-auto-analyzer --background`. You can also start it that way by hand, or from the *Start in the background* action of the menu entry.
- **Notifications** can be set to *Off*, *New vehicles only*, *Notable commits* (default) or *Every commit*, with a test button in the preferences. Notifications for commits with new vehicles are high priority and list the vehicle names.
- **System-tray icon**: left-click shows the window; right-click gives a menu with *Show window*, *Check for new commits* and *Quit*. It uses the StatusNotifierItem protocol (KDE Plasma, Cinnamon, XFCE, Waybar, ...); on GNOME you need the *AppIndicator and KStatusNotifierItem Support* extension. If your desktop has no tray, nothing is shown and everything else works as before. The icon is monochrome (it follows the panel colours) and needs the app to be installed (`./install.sh`) so it is found by name. *Run in the background* and *Start at login* are in Preferences.
- The *Pause* button in the sidebar suspends watching altogether.

## Uninstall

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

## Usage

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

## Where the files go

The app follows the XDG base directories (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` are honoured):

| What | Where |
|---|---|
| GUI settings (language, webhook, token…) | `~/.config/wt-datamines/config.json` |
| `.env` read by the CLI (`GITHUB_TOKEN`, webhook; `~/.env` works too) | `~/.config/wt-datamines/.env` |
| Downloaded images / raw commit dumps | `~/.local/share/wt-datamines/pics/`, `…/dumps/` |
| Last analysed commit + dedup ledger, cron log | `~/.local/state/wt-datamines/last_sha.json`, `watch.log` |
| Local git clone, history of analysed commits | `~/.cache/wt-datamines/repo/`, `history.json` |

Files from older versions are moved there automatically on first launch.

## Configuration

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

## Data source

- [War-Thunder-Datamine](https://github.com/gszabi99/War-Thunder-Datamine) by gszabi99: the commits analysed by this tool.
- [War-Thunder-Live-Version](https://github.com/gszabi99/War-Thunder-Live-Version) by gszabi99: the WiP live and regular live version numbers.

The analysis is automatic and heuristic: it reads what changed in the datamine files, so it can miss or misword things. Treat it as a quick overview, not as an official source.

## Versioning

Versions follow [Semantic Versioning](https://semver.org/) and are tagged on GitHub (`v1.1.0`, …). See [CHANGELOG.md](CHANGELOG.md). The current version is shown in the About window and by `wt-datamines-watch --version`.

**Releasing** (maintainer): bump `__version__` in `wt_datamine_watch.py`, add a `## [x.y.z]` section to `CHANGELOG.md` and push to `main`: a GitHub Action creates the tag `vx.y.z` and the release, using that changelog section as its notes.

## License

MIT, see [LICENSE](LICENSE).

## Checking the Discord webhook

`python3 wt_datamine_watch.py --test-discord` (or *Preferences → Discord webhook → Send a test message*) posts a sample with every category and an image. Network failures are retried a few times; if it still fails, the reason is shown (no connection, rate limit, refused token, deleted webhook).

## Tests

```
python -m unittest discover -s tests -v
```

No network and no GTK needed. They check the Discord limits (10 embeds / 6000 characters per message, nothing dropped), the highlights of a real big update stored in `tests/fixtures/` (37 new vehicles, NKL-26) and that every UI string used is translated. GitHub Actions runs them on each push and pull request, and the release workflow only publishes when they pass.
