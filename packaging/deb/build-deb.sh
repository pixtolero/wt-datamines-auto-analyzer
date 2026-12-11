#!/usr/bin/env bash
# Build a .deb (architecture "all") from the repository: ./packaging/deb/build-deb.sh [outdir]
# Needs dpkg-deb. Installs with install.sh into a staging root, so the layout is the same as every other package.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${1:-$ROOT/dist}"
VERSION="$(python3 "$ROOT/packaging/prepare.py")"
NAME=wt-datamines-auto-analyzer
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

DESTDIR="$STAGE" "$ROOT/install.sh" --prefix /usr >/dev/null
chmod 755 "$STAGE"
mkdir -p "$STAGE/DEBIAN" "$STAGE/usr/share/doc/$NAME"
install -m 644 "$ROOT/LICENSE" "$STAGE/usr/share/doc/$NAME/copyright"
SIZE="$(du -sk "$STAGE/usr" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: $NAME
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, python3-requests
Recommends: git, diffutils
Installed-Size: $SIZE
Maintainer: Pixtolero <pixtolero@users.noreply.github.com>
Homepage: https://github.com/pixtolero/wt-datamines-auto-analyzer
Description: War Thunder datamine watcher and analyzer
 Watches the War Thunder datamine repository and turns every commit into a
 readable analysis (new vehicles, BR changes, events, economy, weapons...),
 with a GTK4 interface, a tray icon and Discord notifications.
CONTROL
mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT/${NAME}_${VERSION}_all.deb" >/dev/null
echo "$OUT/${NAME}_${VERSION}_all.deb"
