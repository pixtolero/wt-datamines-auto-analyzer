#!/usr/bin/env bash
# Install wt-datamines-auto-analyzer: per user by default (no sudo, nothing outside your home directory),
# or system-wide / into a package root with --prefix.
#
#   ./install.sh                       install (or update) for your user
#   ./install.sh --uninstall           remove the app (keeps your settings and state)
#   ./install.sh --purge               uninstall AND delete settings, state and autostart entry
#   ./install.sh --check               check that Python dependencies (GTK4, libadwaita, requests) are installed
#   sudo ./install.sh --prefix /usr    system-wide install (bin/, share/ under that prefix)
#   DESTDIR=pkg ./install.sh --prefix /usr    stage into ./pkg for a .deb / .rpm / PKGBUILD
#
# Per-user install goes to:
#   ~/.local/share/wt-datamines-auto-analyzer/     the Python scripts
#   ~/.local/bin/wt-datamines-auto-analyzer        GUI launcher
#   ~/.local/bin/wt-datamines-watch                command-line launcher (terminal / Discord watcher)
#   ~/.local/share/applications/<app-id>.desktop   menu entry
#   ~/.local/share/icons/hicolor/<size>/apps/      icon (PNG, 48 to 512 px)
# With --prefix /usr the same files go to /usr/bin, /usr/share/wt-datamines-auto-analyzer,
# /usr/share/applications and /usr/share/icons/hicolor.
set -euo pipefail

ACTION=install
PREFIX=""
while [ $# -gt 0 ]; do
    case "$1" in
        --uninstall) ACTION=uninstall ;;
        --purge) ACTION=purge ;;
        --check) ACTION=check ;;
        --prefix) [ $# -ge 2 ] || { echo "--prefix needs a directory" >&2; exit 2; }; PREFIX="$2"; shift ;;
        --prefix=*) PREFIX="${1#--prefix=}" ;;
        -h|--help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
    shift
done
DESTDIR="${DESTDIR:-}"

APP_ID="io.github.pixtolero.WtDataminesAutoAnalyzer"
NAME="wt-datamines-auto-analyzer"
CLI_NAME="wt-datamines-watch"

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
if [ -n "$PREFIX" ]; then
    PREFIX="${PREFIX%/}"
    SHARE="$PREFIX/share"; BIN_DIR="$PREFIX/bin"          # final locations (what the launchers point to)
else
    SHARE="$DATA_HOME"; BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
fi
APP_FINAL="$SHARE/$NAME"
APP_DIR="$DESTDIR$APP_FINAL"                               # where files are written (DESTDIR = staging root)
BIN_OUT="$DESTDIR$BIN_DIR"
LAUNCHER="$BIN_DIR/$NAME"
CLI_LAUNCHER="$BIN_DIR/$CLI_NAME"
DESKTOP_DIR="$DESTDIR$SHARE/applications"
DESKTOP_FILE="$DESKTOP_DIR/$APP_ID.desktop"
METAINFO_FILE="$DESTDIR$SHARE/metainfo/$APP_ID.metainfo.xml"
AUTOSTART_FILE="$CONFIG_HOME/autostart/$APP_ID.desktop"
ICON_THEME="$DESTDIR$SHARE/icons/hicolor"
ICON_SIZES="48 64 128 256 512"

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

refresh_caches() {
    [ -z "$DESTDIR" ] || return 0                          # staging a package: the package manager refreshes them
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$ICON_THEME" 2>/dev/null || true
}

uninstall() {
    rm -rf "$APP_DIR"
    rm -f "$BIN_OUT/$NAME" "$BIN_OUT/$CLI_NAME" "$DESKTOP_FILE" "$METAINFO_FILE"
    for s in $ICON_SIZES; do rm -f "$ICON_THEME/${s}x${s}/apps/$APP_ID.png"; done
    rm -f "$ICON_THEME/symbolic/apps/$APP_ID-symbolic.svg"
    refresh_caches
    echo "Uninstalled $NAME."
    echo "If the app is still running in the background, quit it from its menu (Quit)."
}

case "$ACTION" in
    uninstall)
        uninstall
        echo "Settings ($CONFIG_HOME/wt-datamines), data, state, cache and any autostart entry were kept; use --purge to remove them."
        exit 0
        ;;
    purge)
        uninstall
        rm -rf "$CONFIG_HOME/wt-datamines" "$DATA_HOME/wt-datamines" "${XDG_STATE_HOME:-$HOME/.local/state}/wt-datamines" "$CACHE_HOME/wt-datamines"
        rm -f "$AUTOSTART_FILE"
        echo "Settings, data, state, cache and autostart entry removed."
        exit 0
        ;;
    check)
        missing=0
        if ! python3 -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')" 2>/dev/null; then
            echo "Missing: GTK4 / libadwaita for Python (gi)" >&2
            missing=1
        fi
        if ! python3 -c "import requests" 2>/dev/null; then
            echo "Missing: requests for Python" >&2
            missing=1
        fi
        if [ "$missing" -eq 0 ]; then
            echo "All dependencies found."
            exit 0
        fi
        cat >&2 <<'MSG'
Install the missing dependencies:
  Fedora        sudo dnf install python3-gobject gtk4 libadwaita python3-requests
  Debian/Ubuntu sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-requests
  Arch/CachyOS  sudo pacman -S python-gobject gtk4 libadwaita python-requests
MSG
        exit 1
        ;;
esac

for f in wt_datamine_watch.py wt_datamine_gui.py wt_datamine_tray.py wt_datamine_home.py i18n_gui.py i18n_highlights.py \
         "packaging/$APP_ID.desktop" "packaging/$APP_ID.metainfo.xml" "packaging/icons/512x512/$APP_ID.png" "packaging/icons/symbolic/$APP_ID-symbolic.svg"; do
    [ -f "$SRC/$f" ] || { echo "Missing $f next to install.sh" >&2; exit 1; }
done

if [ -n "$DESTDIR" ]; then :; elif ! python3 - <<'PY' 2>/dev/null
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import requests
PY
then
    cat >&2 <<'MSG'
Warning: GTK4 / libadwaita / requests for Python were not found. The GUI will not start until you install them:
  Fedora        sudo dnf install python3-gobject gtk4 libadwaita python3-requests
  Debian/Ubuntu sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-requests
  Arch/CachyOS  sudo pacman -S python-gobject gtk4 libadwaita python-requests
Continuing the installation anyway.
MSG
fi

mkdir -p "$APP_DIR" "$BIN_OUT" "$DESKTOP_DIR"
install -m 644 "$SRC/wt_datamine_watch.py" "$SRC/wt_datamine_gui.py" "$SRC/wt_datamine_tray.py" "$SRC/wt_datamine_home.py" "$SRC/i18n_gui.py" "$SRC/i18n_highlights.py" "$APP_DIR/"
for s in $ICON_SIZES; do
    mkdir -p "$ICON_THEME/${s}x${s}/apps"
    install -m 644 "$SRC/packaging/icons/${s}x${s}/$APP_ID.png" "$ICON_THEME/${s}x${s}/apps/$APP_ID.png"
done
mkdir -p "$ICON_THEME/symbolic/apps"           # monochrome icon of the system tray
install -m 644 "$SRC/packaging/icons/symbolic/$APP_ID-symbolic.svg" "$ICON_THEME/symbolic/apps/$APP_ID-symbolic.svg"

cat > "$BIN_OUT/$NAME" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$APP_FINAL/wt_datamine_gui.py" "\$@"
LAUNCH
chmod 755 "$BIN_OUT/$NAME"

cat > "$BIN_OUT/$CLI_NAME" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$APP_FINAL/wt_datamine_watch.py" "\$@"
LAUNCH
chmod 755 "$BIN_OUT/$CLI_NAME"

# Absolute Exec paths: ~/.local/bin is not always on the PATH of a desktop session.
sed -e "s|^Exec=wt-datamines-auto-analyzer --background|Exec=$LAUNCHER --background|" \
    -e "s|^Exec=wt-datamines-auto-analyzer\$|Exec=$LAUNCHER|" \
    "$SRC/packaging/$APP_ID.desktop" > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"
install -Dm 644 "$SRC/packaging/$APP_ID.metainfo.xml" "$METAINFO_FILE"      # AppStream data (software centres)

refresh_caches

echo "Installed $NAME -> $APP_FINAL${DESTDIR:+ (staged in $DESTDIR)}"
echo "Launch it from your application menu (\"WT Datamines Auto Analyzer\") or with: $NAME"
echo "Command-line watcher: $CLI_NAME --help"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Note: $BIN_DIR is not on your PATH; the menu entry works anyway." ;;
esac
echo "Tip: for private-API limits and Discord alerts, see the Configuration section of the README (GITHUB_TOKEN, webhook)."
