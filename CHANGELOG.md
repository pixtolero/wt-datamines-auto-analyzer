# Changelog

All notable changes to this project. Format based on [Keep a Changelog](https://keepachangelog.com/), versions follow [Semantic Versioning](https://semver.org/): the version number lives in `wt_datamine_watch.py` (`__version__`), is shown in the About window and by `wt-datamines-watch --version`.

## [1.1.0] - 2026-12-04

### Added
- **Highlights block** at the top of every analysis: new vehicles (tier, BR, premium / event, release date), removed vehicles, BR changes, events, decals / titles / medals / profile frames, new vehicle art, UI script reworks, mission join-in-progress notes, trophies.
- **Pre-order packs** (🛒) detected from the `…_preorder` entitlements and their reward titles, shown first, plus a line for other new packs and bonuses.
- **Sound changes** (🔊): new / removed entries and banks in `sound_studio.blkx`, and sound path / event changes in other files.
- **System-tray icon** (StatusNotifierItem, no extra dependency): left click shows the window, right-click menu with *Show window*, *Check for new commits* and *Quit*.
- `wt-datamines-watch --version`.

### Changed
- Highlights are shown as cards: big icon and headline, details as a bullet list, one colour per kind. A 🛒 badge appears in the commit list.
- Notifications fall back to the freedesktop notification service when the app is not installed (GNOME ignores them otherwise); clicking one opens its commit.

## [1.0.0] - 2026-12-02

### Added
- Commit analysis engine (terminal, Discord webhook) and GTK4 / libadwaita GUI.
- Dev / WiP live / regular live versions in the sidebar.
- Preferences: sync interval, own Discord webhook, notifications, background mode; English, French, German, Italian, Spanish and Russian interface.
- Desktop notifications, background mode and start at login.
- Per-user `install.sh`, `.desktop` entry, icons, README, MIT licence, improved About window.
