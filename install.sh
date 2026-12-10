#!/usr/bin/env bash
# Per-user install of wt-datamines-auto-analyzer: no sudo, nothing outside your home directory.
#
#   ./install.sh              install (or update)
#   ./install.sh --uninstall  remove the app (keeps your settings and state)
#   ./install.sh --purge      uninstall AND delete settings, state and autostart entry
#
# Installs to:
#   ~/.local/share/wt-datamines-auto-analyzer/     the Python scripts
#   ~/.local/bin/wt-datamines-auto-analyzer        GUI launcher
#   ~/.local/bin/wt-datamines-watch                command-line launcher (terminal / Discord watcher)
#   ~/.local/share/applications/<app-id>.desktop   menu entry
#   ~/.local/share/icons/hicolor/<size>/apps/      icon (PNG, 48 to 512 px)
set -euo pipefail

APP_ID="io.github.pixtolero.WtDataminesAutoAnalyzer"
NAME="wt-datamines-auto-analyzer"
CLI_NAME="wt-datamines-watch"

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_DIR="$DATA_HOME/$NAME"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
LAUNCHER="$BIN_DIR/$NAME"
CLI_LAUNCHER="$BIN_DIR/$CLI_NAME"
DESKTOP_DIR="$DATA_HOME/applications"
DESKTOP_FILE="$DESKTOP_DIR/$APP_ID.desktop"
AUTOSTART_FILE="$CONFIG_HOME/autostart/$APP_ID.desktop"
ICON_THEME="$DATA_HOME/icons/hicolor"
ICON_SIZES="48 64 128 256 512"

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

refresh_caches() {
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$ICON_THEME" 2>/dev/null || true
}

uninstall() {
    rm -rf "$APP_DIR"
    rm -f "$LAUNCHER" "$CLI_LAUNCHER" "$DESKTOP_FILE"
    for s in $ICON_SIZES; do rm -f "$ICON_THEME/${s}x${s}/apps/$APP_ID.png"; done
    rm -f "$ICON_THEME/symbolic/apps/$APP_ID-symbolic.svg"
    refresh_caches
    echo "Uninstalled $NAME."
    echo "If the app is still running in the background, quit it from its menu (Quit)."
}

case "${1:-}" in
    --uninstall)
        uninstall
        echo "Settings ($CONFIG_HOME/wt-datamines), data, state, cache and any autostart entry were kept; use --purge to remove them."
        exit 0
        ;;
    --purge)
        uninstall
        rm -rf "$CONFIG_HOME/wt-datamines" "$DATA_HOME/wt-datamines" "${XDG_STATE_HOME:-$HOME/.local/state}/wt-datamines" "$CACHE_HOME/wt-datamines"
        rm -f "$AUTOSTART_FILE"
        echo "Settings, data, state, cache and autostart entry removed."
        exit 0
        ;;
    -h|--help)
        sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
        exit 0
        ;;
    "") ;;
    *)
        echo "Unknown option: $1 (try --help)" >&2
        exit 2
        ;;
esac

for f in wt_datamine_watch.py wt_datamine_gui.py wt_datamine_tray.py \
         "packaging/$APP_ID.desktop" "packaging/icons/512x512/$APP_ID.png" "packaging/icons/symbolic/$APP_ID-symbolic.svg"; do
    [ -f "$SRC/$f" ] || { echo "Missing $f next to install.sh" >&2; exit 1; }
done

if ! python3 - <<'PY' 2>/dev/null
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

mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR"
install -m 644 "$SRC/wt_datamine_watch.py" "$SRC/wt_datamine_gui.py" "$SRC/wt_datamine_tray.py" "$APP_DIR/"
for s in $ICON_SIZES; do
    mkdir -p "$ICON_THEME/${s}x${s}/apps"
    install -m 644 "$SRC/packaging/icons/${s}x${s}/$APP_ID.png" "$ICON_THEME/${s}x${s}/apps/$APP_ID.png"
done
mkdir -p "$ICON_THEME/symbolic/apps"           # monochrome icon of the system tray
install -m 644 "$SRC/packaging/icons/symbolic/$APP_ID-symbolic.svg" "$ICON_THEME/symbolic/apps/$APP_ID-symbolic.svg"

cat > "$LAUNCHER" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$APP_DIR/wt_datamine_gui.py" "\$@"
LAUNCH
chmod 755 "$LAUNCHER"

cat > "$CLI_LAUNCHER" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$APP_DIR/wt_datamine_watch.py" "\$@"
LAUNCH
chmod 755 "$CLI_LAUNCHER"

# Absolute Exec paths: ~/.local/bin is not always on the PATH of a desktop session.
sed -e "s|^Exec=wt-datamines-auto-analyzer --background|Exec=$LAUNCHER --background|" \
    -e "s|^Exec=wt-datamines-auto-analyzer\$|Exec=$LAUNCHER|" \
    "$SRC/packaging/$APP_ID.desktop" > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"

refresh_caches

echo "Installed $NAME -> $APP_DIR"
echo "Launch it from your application menu (\"WT Datamines Auto Analyzer\") or with: $NAME"
echo "Command-line watcher: $CLI_NAME --help"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Note: $BIN_DIR is not on your PATH; the menu entry works anyway." ;;
esac
echo "Tip: for private-API limits and Discord alerts, see the Configuration section of the README (GITHUB_TOKEN, webhook)."
