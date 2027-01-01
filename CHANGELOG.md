# Changelog

All notable changes to this project. Format based on [Keep a Changelog](https://keepachangelog.com/), versions follow [Semantic Versioning](https://semver.org/): the version number lives in `wt_datamine_watch.py` (`__version__`), is shown in the About window and by `wt-datamines-watch --version`.

## [1.8.0] - 2027-01-01

### Added
- Button to analyse the shown commit again (`Ctrl+Shift+R`), so that older commits benefit from newer highlights.
- `Ctrl+R` / `F5` check for new commits.
- Tooltips on the commit list: author, date and first highlights.
- Dumps 2.63.0.53 and .54: `📡` RWR identification codes, `🎯` nuke plane fixes and SAM site arrangement, `🧰` nuke plane loadouts.
- Highlights name nuke planes, sensors and new loadouts instead of showing internal ids.

### Fixed
- A modification moved in the tree is no longer reported as new, and the really new one is now listed.
- A brand-new missile is no longer listed as "rebalanced".

## [1.7.0] - 2026-12-30

### Added
- Home page in the app: changes since your last visit, recent new vehicles, BR and penalties, current events, game versions and watch state, and the app's own news.

### Changed
- The commit list says what a commit is about (vehicles, BR, weapons…) instead of a number of sections.
- Dumps 2.63.0.49 and .50: `🎯` air defence target priorities, `💰` max players of the ground kill SL budget, `🛸` launched drones get their own unit ID.
- Dumps 2.63.0.51 and .52: `📡` helmet sight range changes, `🔊` new RWR voice warnings by category (instead of the raw lists), `🖼️` new loading screens (no longer reported as mission files).

## [1.6.2] - 2026-12-28

### Fixed
- `N011R` is a radar, not a weapon: the line "New weapons added to aircraft" is now `📡 Radar warning receivers: N011R added to the threat lists of aircraft`.

### Changed
- Dump 2.63.0.48: `✈️` the same arm coordinate moved on several aircraft (P-47), `🎥` lens distortion disabled for infantry, shorter map names for Nuclear Escalation.

## [1.6.1] - 2026-12-28

### Changed
- `📡` the sensors line now shows vehicle names (and each name once) instead of raw ids like `f_16c_block_50_germany_killstreak`.
- `🧰` new loadouts: killstreak and tutorial copies of a loadout are counted (`+6 killstreak / tutorial variants`) instead of listed one by one.
- New highlight when an id such as `N011R` is added to the lists of aircraft (PR #4).

## [1.6.0] - 2026-12-25

### Changed
- **Major refactoring**: `build_highlights()` reduced from ~686 to ~84 lines (−88%) by extracting 18 focused `_hl_*` helper functions, each with dedicated tests.
- **i18n extraction**: `STRINGS` moved to `i18n_gui.py` (−716 lines from GUI), `HL_TEXT` + `_MORE*_HL` moved to `i18n_highlights.py` (−215 lines from watch).
- **Code quality**: fixed `\0` separator hack in new-vehicle grouping (now uses tuple keys), replaced `mission_groups` list with `MissionGroup` dataclass, removed duplicate imports, narrowed bare `except Exception` clauses.
- **Quick wins**: `requirements.txt` pins `requests>=2.28`, `install.sh --check` mode added for dependency verification, gear ratio parsing extracted to `_parse_float_list()` helper.
- **Tests**: 15 new tests for extracted `_hl_*` functions (102 total, all passing).
- **Packaging**: `install.sh` now includes `i18n_gui.py` and `i18n_highlights.py` so all packages (.deb, .rpm, Arch, Nix, Flatpak) work correctly.

## [1.5.32] - 2026-12-25

### Changed
- Dumps 2.63.0.36 to .40: several new vehicles with the same facts (the six F-16C nuke variants) share one `🆕` line, `🛒` vehicles hidden unless owned / Marketplace, `🎯` new mission files (Northern Islands, Archipelago).
- Dumps 2.63.0.41 to .45:
  - `🚙` gearbox ratio changes show the resulting top speed change (NKL-26, NKL-26 (M-8), MR-VP: forward ≈ +16.5 %, reverse ≈ +66.7 %).
  - `🛰️` GNSS launching switched off (or on) on missiles (ASM-3, Kh-35U / UE, Termit, Harpoon…).
  - `👁️` visual detection settings (base range, range per metre of target size, below-horizon multiplier).
  - `🛡️` chaff added to (or removed from) the countermeasure launchers of a vehicle (F-16C killstreak variants).
  - `🎨` new decals are reported with their name, `✈️` flight model changes of the aerodynamic centre (Mach) are named, and the IR seeker `gateWidth` joins the `🚀` weapon card next to `rangeBand2`.
  - `🎯` mission objects edited with as many lines added as removed are reported as probably moved (with the map names), the removal of `timeToLoseInstantDetection` and `🔇` disabled airfield sounds are listed.
- Quotes: a text that itself starts with a quote (`"Looking into 2027" decal`) keeps it; untranslated promo banner keys (`#unlocks/chapter/aerosledge`) show as `Aerosledge`; event titles / decal names no longer appear twice (`🏷️` / `🎨` and `📝`).

## [1.5.31] - 2026-12-23

### Changed
- Dumps 2.63.0.32 / .33: `🎨` skins whose camouflage type changed (Hummel, VN20 → desert) and `🏷️` new event titles (Aerosledger).

## [1.5.30] - 2026-12-22

### Changed
- Highlights for the 2.63.0.27 dump: sensors changed in bulk show a count (`29 sensors (…, +26)`), a mission whose player slots were raised (`🎯 … 64 per team`) and the Nuclear Escalation alarm sound are reported.
- Dumps 2.63.0.28 to .30: `📣` new popups and promo banners, `🚀` MMPM launcher speed, `🛡️` spall liners added, `📡` radar designation source type set on many sensors, `🎯` heavily reworked missions, `🎨` new profile backgrounds; `reloadTimeMult` joins the gun / ammo card.

## [1.5.29] - 2026-12-19

### Fixed
- Preferences: the notification category rows whose title contains "&" (Images & camouflages, Weapons & loadouts, Texts & unlocks) showed an empty title.

## [1.5.28] - 2026-12-16

### Changed
- Highlights from the 2.63.0.9 analysis: skin packs merge the same aircraft sold in several nations (`F-35A ×13 (6 variants)`), vehicles with a big damage-model / armour rework (HIMAG-A) appear in `🛠 Reworked vehicles`, and a `🚢` line reports the submarine mine / torpedo drop speed change.

## [1.5.27] - 2026-12-16

### Changed
- Highlights from the 2.63.0.5 analysis: a skin pack for many vehicles is now one `🎨` line per price (instead of one line per vehicle), identical sound changes across files are merged, and the helicopter IR brightness multipliers are counted instead of listed as new weapons.

## [1.5.26] - 2026-12-14

### Fixed
- Start at login: an autostart entry pointing to a launcher that no longer exists (for example `~/.local/bin` after switching from `install.sh` to a package) is repaired when the app starts, so it is launched at the next login.

## [1.5.25] - 2026-12-12

### Added
- Highlights from the 2.62.0.35 analysis: `🎯` anti-air targeting added to the guns of N ground vehicles, `✈️` empty mass and engine changes, and tanks whose file was too big for the API diff now appear in `🛠 Reworked vehicles`.
- Translations of the new phrases (fr, it, es, de, ru).

## [1.5.24] - 2026-12-12

### Added
- Highlights modelled on the 2.62.0.34 analysis: a detailed `📈 BR penalties:` line (modification → +0.3: vehicles), a `🎯` line for submarine spawns removed from maps and for airfield settings edited on many maps, and a `📡 Sensors changed:` line (elevation limits, range, match sector).
- The `🔧` modifications card now also appears when a single modification is added, and vehicles with the same change share one line.

### Changed
- Vehicles with the same BR range change share one `📈` line; many weapons with the same change are shown as a count with the first names.
- New highlight phrases translated (fr, it, es, de, ru); dump 2.62.0.34 added to the regression tests.

## [1.5.23] - 2026-12-11

### Added
- Nix / NixOS package: `flake.nix` (`nix run github:pixtolero/wt-datamines-auto-analyzer`), `default.nix` and an overlay, built by the packages workflow.

## [1.5.22] - 2026-12-11

### Added
- Packages built by the release workflow and attached to each release: `.deb`, `.rpm`, Arch `.pkg.tar.zst` and a Flatpak bundle (`packaging/`, `.github/workflows/packages.yml`); the AppStream metainfo is installed for software centres.

## [1.5.21] - 2026-12-10

### Added
- Highlights from the 2.62.0.33 analysis: tech tree requirements (vehicles to buy before the next tier, from `rank.blkx`), flight model changes (wing geometry, drag / lift, fuel tanks), active protection systems, naval equipment (smoke screen, damage control), sensor detection lists, mission areas renamed / repositioned, research cost (RP) in the economy card with the biggest moves.
- Heavy reworks of a single area (damage model of submarines, J-35) are listed as reworked vehicles; brand-new vehicles never are.
- Weapons: range tables of missiles are summarised ("range tables reworked") instead of listing arrays of numbers.
- `install.sh --prefix /usr` for a system-wide install (`/usr/bin`, `/usr/share/wt-datamines-auto-analyzer`, `/usr/share/applications`, `/usr/share/icons/hicolor`) and `DESTDIR` staging for distribution packages.

## [1.5.20] - 2026-12-10

### Changed
- Files now live in the XDG folders (`~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache`, each under `wt-datamines/`); `XDG_*_HOME` is honoured. No more `~/PixtoMonitor`.
- Settings, state, clone, images, dumps, log and `.env` from earlier versions are moved automatically on first launch (nothing is overwritten).
- `PIXTO_MONITOR_PATH` is gone; `DATAMINE_PICS_DIR`, `DATAMINE_DUMP_DIR`, `DATAMINE_STATE_FILE`, `DATAMINE_GIT_DIR` still override the defaults.
- `install.sh --purge` removes the new folders.

## [1.5.19] - 2026-12-10

### Changed
- Discord highlights as PNG: the image is split into several pictures of at most 1600 px tall (readable in the chat) instead of one very long strip; more than 10 pictures are sent in several messages instead of being cut.

## [1.5.18] - 2026-12-10

### Changed
- The Discord embed announcing a new game version no longer has a footer.

## [1.5.17] - 2026-12-09

### Added
- Highlights are translated into the interface language (fr, it, es, de, ru), in the app, exports, image export and Discord.
- Search also looks in the other analysed commits (highlights, notes, changed-file paths); click a result to open that commit.
- "What's new" in the About window is translated.

## [1.5.16] - 2026-12-09

### Fixed
- Discord PNG rendering requested from the main thread no longer waits for itself (found by the new GTK CI job).

## [1.5.15] - 2026-12-09

### Added
- Highlights: **missions** (submarines spawning at periscope depth, removed submarine switch, removed targets), **aircraft features** (arrestor hook, chutes, automatic bay doors…) and **reworked vehicles** (which parts changed: damage model, optics, chassis, loadouts).
- GTK smoke tests (CI job under xvfb, informative) and regression tests on the three latest real dumps.

### Changed
- Weapon names: "User Cannon" and the caliber prefix are dropped; duplicates removed in the new-weapons card.
- Missions no longer report meaningless "variables → variables" notes.

## [1.5.14] - 2026-12-09

### Added
- Highlights: **tech tree tier moves** (🌳), **loadout changes per vehicle** grouped by size (🧰) and **updated vehicle art** (replaced pictures) in the images card.

## [1.5.13] - 2026-12-09

### Changed
- Discord: the webhook's own name and avatar are used (the "WT Datamine Watch" name is no longer forced).
- The PNG highlights message no longer carries a commit link (only the title and short id).
- The refresh button tooltip says it forces the detection of new commits.

## [1.5.12] - 2026-12-09

### Fixed
- The GUI crashed at start-up (`NameError: discord_pngs`) since 1.5.11: the Discord image renderer is now registered after its definition.

## [1.5.11] - 2026-12-09

### Added
- **Discord as image**: a Preferences switch sends the highlights as PNG picture(s) (the cards of the GUI, one column, up to 25 cards per image) instead of embeds; falls back to embeds if there is no highlight or the rendering fails. GUI only.

## [1.5.10] - 2026-12-09

### Added
- **Update check**: a toast + notification when a newer GitHub release exists (Preferences switch).
- **GitHub token** field in Preferences (raises the API limit from 60 to 5000 requests/hour); a clearer message when the limit is reached.
- **History**: analysed commits are kept between sessions; older ones appear at the end of the list and reopen without downloading.
- **Notification categories** (Preferences): only be notified about new vehicles, BR changes, images, economy, weapons, sounds, texts…
- Diff prefetch timing is printed in the terminal (`local diffs: N files … in X s`).
- Highlights: weapons reworked wording; clearer titles for grouped sections.

### Fixed
- Missing "Save all as a PNG file" translation (it, es, ru, de).

## [1.5.9] - 2026-12-08

### Added
- Highlights: **new / removed loadouts**, **new weapons**, **gun / ammo changes** (ammo count, recoil…) and a **New texts** card (controls, menus, missions, submarine maps, renames).

### Changed
- Vehicle art and gun cards list each display name once, without variant decorations.

## [1.5.8] - 2026-12-08

### Added
- **Economy summary** highlight: number of vehicles touched and the trend of each price (repair cost AB / RB / SB, purchase cost…).

### Changed
- Weapons and modifications in the highlights show their in-game names (from `units_weaponry.csv` / `units_modifications.csv`) instead of raw ids.

## [1.5.7] - 2026-12-08

### Added
- Export menu: "Save all as a PNG file…" (bypasses the clipboard); the image size is printed in the terminal and export errors are shown in the toast.

## [1.5.6] - 2026-12-08

### Changed
- New colour icon, matching the monochrome pickaxe + magnifier (no more WT logo).

### Fixed
- Image export: the highlight cards are now drawn directly (text + shapes) instead of snapshotting the live widgets, which produced an empty dark strip on some setups.

## [1.5.5] - 2026-12-08

### Added
- **Weapons rebalanced** highlight: weapons with the same change (lock mode, ranges, launch angles, guidance timings…) are grouped on one line.
- **Modification changes** highlight per vehicle: removed / added / requirements changed (cockpit instruments are ignored).

## [1.5.4] - 2026-12-08

### Changed
- All the new images (profile frames, decals, vehicle art) are grouped in a single highlight card; numbered animation frames are collapsed (e.g. "30 frames 000–029") and vehicles with the same number of files are listed together.

## [1.5.3] - 2026-12-08

### Added
- **Camouflage unlocks** (`skins.blkx`) are highlighted with their GE price (free / not sold / N GE each).
- **Economy notes**: repair cost (AB / RB / SB), purchase cost and multiplier changes are listed per vehicle.

### Fixed
- Image export: the clipboard now receives a PNG (and the texture); if it refuses, a PNG is saved in the Pictures folder.

### Changed
- Missiles, AA and ground weapons are no longer hidden on big commits: up to 320 files are diffed locally (was 40), downloaded in parallel with a progress indicator.

## [1.5.2] - 2026-12-07

### Changed
- **Sound highlights are much more detailed**: `sound_studio.blkx` is now compared structurally (both versions are read, so it also works when GitHub sends no diff). Every new / removed sound definition is listed with its path and events, new / removed settings too, and every changed value inside the existing sections (`misc_effects`, `speechSound`, banks…), with additions and removals grouped per section.
- "UI scripts reworked" (reactivegui `.nut` / `.das` changes) is no longer a highlight: it was noise. The files still appear in the detailed sections and in the search.

## [1.5.1] - 2026-12-07

### Added
- **Notifications for game version changes**: a desktop notification when the Dev, WiP live or Regular live version changes (e.g. `WiP live: 2.61.0.64 → 2.61.0.65`), and a short Discord message for the live versions. The last known versions are stored, so nothing is sent on the first run. Can be switched off in Preferences → Notifications.

## [1.5.0] - 2026-12-06

### Added
- **Send a test message** to the Discord webhook (Preferences → Discord webhook → *Send a test message*, or `--test-discord`): a sample with every category and an image, to check the webhook and the layout.
- **Export all the highlights** at once: *Export* menu on the highlights group, *Copy all as Markdown* or *Copy all as one image* (a sheet of the visible cards, several columns when there are many).
- **Network errors**: transient failures (no connection, timeouts, HTTP 429 and 5xx) are retried with a growing delay on GitHub and Discord; the reason of a final failure is explained (no connection, timeout, GitHub rate limit with the minutes left, refused token, deleted or invalid webhook) in the status bar and the toasts, in the six languages.

## [1.4.1] - 2026-12-06

### Changed
- Discord: the images are sent in a message of their own **after** the embeds (Discord always draws attachments above the embeds of the same message).

## [1.4.0] - 2026-12-06

### Added
- **Export a highlight**: each highlight card has a copy menu (*Copy as Markdown* / *Copy as image*; the image is rendered from the card and put on the clipboard).
- **Automated tests** (`python -m unittest discover -s tests`): Discord limits, nothing dropped from the highlights, the 2.62.0.21 big update as a golden test (37 new vehicles, NKL-26), translations. They run on every push and pull request, and a release is only created when they pass.

### Changed
- **Discord, normal mode**, now uses the same layout as *highlights only*: header, then one coloured embed per category (highlights, changed files by category, shop details, detailed notes), as many messages as needed up to 6, with a note when the rest is cut. The Markdown file and the 25-field embed are gone.
- The progress bar labels are translated (English, French, Italian, Spanish, Russian, German).

## [1.3.3] - 2026-12-06

### Changed
- **Discord *highlights only*** now sends the complete highlights as text instead of a 25-field embed: one coloured embed per category (🆕 new vehicles, 📈 BR changes, 🛒 pre-orders, 🚂 vehicle models, 🪖 infantry, 🎉 events, 🎨 skins & art, 🔊 sounds…), as many messages as Discord's limits require (10 embeds / 6000 characters each), then the relevant images. Nothing is cut and BR changes no longer disappear behind the new vehicles.
- The Markdown file is no longer attached to Discord messages.

## [1.3.2] - 2026-12-06

### Added
- **Monochrome system-tray icon** (axe and magnifier, `…-symbolic.svg`) that follows the panel colours; installed by `install.sh`. *Run in the background* and *Start at login* stay in Preferences.
- **Progress bar** (with the current step) while a commit is being analysed.
- Search also lists the **changed files whose path matches** (status and size of the change), for names that only appear in file paths.

### Changed
- The icon now shows a **pickaxe** instead of an axe (application icon and monochrome tray icon).
- Smaller titles, icons and cards in the highlights.

## [1.3.1] - 2026-12-05

### Added
- **Relevant images in the highlights**: the statcard and tech-tree art of the new vehicles, avatar frames and decals are shown as a gallery under the highlights (and are no longer repeated in the images section).
- Discord *highlights only* also attaches these images (up to 9; the first one is shown in the embed).

### Changed
- **No more "+N more"**: the highlights list every vehicle (with tier, BR, premium and release date), every BR change, sound, event text, unlock, frame, art and trophy instead of the first few. Sections show all their notes (a section of more than 300 notes folds the rest behind one *Show N more* row).
- Rare finds (unusual chassis such as aerowagons, pre-orders) now come first in the highlights.
- *Copy as Markdown* and the file attached to Discord contain the complete analysis (no 300-section / 14-note limit).
- Discord *highlights only*: a highlight longer than one embed field continues in further fields, and when there are more highlights than an embed can hold, the complete list is attached as `highlights_<sha>.md`.

## [1.3.0] - 2026-12-05

### Added
- **Search** in the displayed commit (magnifier button or `Ctrl+F`): filters the highlights and every section of every part at once, shows only the matching notes (the whole section if its title matches), highlights the hits and reports how many there are. `Esc` closes the bar and clears the filter.

## [1.2.1] - 2026-12-05

### Fixed
- **New vehicles, BR changes and events were missing on huge commits** (major updates): GitHub omits most diffs there, and the rebuild of the missing ones was spent on thousands of vehicle models, never reaching `shop.blkx`, `wpcost.blkx`, `unittags.blkx` and the vehicle / event texts. These key files are now always rebuilt first.

### Changed
- The vehicles beyond the first eight are listed in one compact line with their tier and BR instead of "+N more".
- Unusual chassis (aerowagons…) are highlighted even when the shop already lists them; new infantry gets its own line (🪖); in-game name decorations are dropped in the highlights.

## [1.2.0] - 2026-12-05

### Added
- **New vehicle models in the highlights**: vehicle model files added to the datamine are listed even when the shop does not mention them yet (🧩), unusual chassis such as aerowagons like the NKL-26 get their own line (🚂), and AI / scenery models (coastal missiles, trains) are summarised on one line (🛰️).
- **Parts**: a big commit is no longer cut at 300 sections. The GUI shows every section, 40 at a time, in *Part 1*, *Part 2*, … tabs built on demand.

- **Discord: highlights only** option (Preferences, or `DATAMINE_DISCORD_HIGHLIGHTS_ONLY=1`): a short embed with one field per highlight; commits without highlights are not sent.

### Changed
- Sections are colour-coded in the GUI: a category chip (params, weapon, mission, texts, event, cosmetic, code, vehicle…), a bigger bold title, and a + / − / ≠ tag on every note with the changed key in bold.
- Notes past the per-section limit are folded behind a *Show N more* row instead of being dropped.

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
