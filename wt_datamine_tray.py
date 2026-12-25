"""System-tray icon for the GTK4 GUI, without any extra dependency.

GTK4 has no tray API, so this speaks the StatusNotifierItem D-Bus protocol (the one used by KDE Plasma,
GNOME with the AppIndicator extension, Cinnamon, XFCE, Waybar, ...) and exports the right-click menu with
the com.canonical.dbusmenu protocol, both through Gio. If no StatusNotifier host is running, nothing
happens and the app works as before.
"""
import os
import sys
from pathlib import Path

from gi.repository import Gio, GLib

SNI_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/></method>
    <method name="Activate"><arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/></method>
    <method name="Scroll"><arg type="i" name="delta" direction="in"/><arg type="s" name="orientation" direction="in"/></method>
    <signal name="NewStatus"><arg type="s" name="status"/></signal>
    <signal name="NewIcon"/>
    <signal name="NewTitle"/>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="a(ia{sv})" name="properties" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="name" direction="in"/>
      <arg type="v" name="value" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" name="events" direction="in"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="ai" name="updatesNeeded" direction="out"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})" name="updatedProps"/>
      <arg type="a(ias)" name="removedProps"/>
    </signal>
    <signal name="LayoutUpdated"><arg type="u" name="revision"/><arg type="i" name="parent"/></signal>
    <signal name="ItemActivationRequested"><arg type="i" name="id"/><arg type="u" name="timestamp"/></signal>
  </interface>
</node>
"""


class Tray:
    """items: list of (label, callback) or None for a separator; `on_activate` runs on left click."""

    def __init__(self, app_id: str, title: str, items: list, on_activate):
        self.app_id, self.title, self.on_activate = app_id, title, on_activate
        self.icon_name = self._pick_icon(app_id)
        self.items = items
        self.revision = 1
        self.conn = None
        self._reg_ids: list = []
        self._own_id = 0
        self._watch_id = 0
        self._have_name = False
        self._watcher = False
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

    @staticmethod
    def _pick_icon(app_id: str) -> str:
        """Monochrome "<id>-symbolic" icon (follows the panel colours) when installed, else the colour icon."""
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        dirs = [data] + [Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
        name = f"{app_id}-symbolic"
        if any((d / "icons" / "hicolor" / "symbolic" / "apps" / f"{name}.svg").is_file() for d in dirs):
            return name
        return app_id

    # --- lifecycle -------------------------------------------------------------------------------
    def start(self) -> bool:
        try:
            self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
            menu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
            self._reg_ids.append(self.conn.register_object(SNI_PATH, sni, self._sni_call, self._sni_get, None))
            self._reg_ids.append(self.conn.register_object(MENU_PATH, menu, self._menu_call, self._menu_get, None))
            self._own_id = Gio.bus_own_name_on_connection(
                self.conn, self.bus_name, Gio.BusNameOwnerFlags.NONE, self._name_acquired, None)
            # (re-)register whenever a StatusNotifierWatcher appears, so it also works if the panel starts later
            self._watch_id = Gio.bus_watch_name_on_connection(
                self.conn, WATCHER, Gio.BusNameWatcherFlags.NONE, self._watcher_up, None)
            return True
        except Exception as e:                                  # no session bus, bad GLib… -> no tray
            print(f"tray: disabled: {e}", file=sys.stderr)
            self.conn = None
            return False

    def stop(self):
        if not self.conn:
            return
        for rid in self._reg_ids:
            self.conn.unregister_object(rid)
        self._reg_ids = []
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
        if self._own_id:
            Gio.bus_unown_name(self._own_id)
        self.conn = None

    # The item may only be announced once our bus name is really ours AND a watcher exists.
    def _name_acquired(self, conn, name):
        self._have_name = True
        self._register()

    def _watcher_up(self, conn, name, owner):
        self._watcher = True
        self._register()

    def _register(self):
        if not (self.conn and self._have_name and self._watcher):
            return

        def done(conn, res):
            try:
                conn.call_finish(res)
            except Exception as e:                       # visible with: python3 wt_datamine_gui.py
                print(f"tray: RegisterStatusNotifierItem failed: {e}", file=sys.stderr)
        self.conn.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                       GLib.Variant("(s)", (self.bus_name,)), None, Gio.DBusCallFlags.NONE, 5000, None, done)

    def set_items(self, items: list):
        """Replace the menu entries (e.g. after a language change)."""
        self.items = items
        self.revision += 1
        if self.conn:
            self.conn.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                                  GLib.Variant("(ui)", (self.revision, 0)))

    # --- StatusNotifierItem ----------------------------------------------------------------------
    def _sni_get(self, conn, sender, path, iface, prop):
        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", self.app_id),
            "Title": GLib.Variant("s", self.title),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconName": GLib.Variant("s", self.icon_name),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        return values.get(prop)

    def _sni_call(self, conn, sender, path, iface, method, params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._safe, self.on_activate)
        invocation.return_value(None)                           # ContextMenu / Scroll: the host draws the menu

    # --- dbusmenu --------------------------------------------------------------------------------
    def _item_props(self, idx: int) -> dict:
        entry = self.items[idx - 1]
        if entry is None:
            return {"type": GLib.Variant("s", "separator")}
        return {"label": GLib.Variant("s", entry[0]), "enabled": GLib.Variant("b", True),
                "visible": GLib.Variant("b", True)}

    def _layout(self):
        children = [GLib.Variant("(ia{sv}av)", (i, self._item_props(i), [])) for i in range(1, len(self.items) + 1)]
        root = {"children-display": GLib.Variant("s", "submenu")}
        return GLib.Variant("(u(ia{sv}av))", (self.revision, (0, root, children)))

    def _menu_get(self, conn, sender, path, iface, prop):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(prop)

    def _menu_call(self, conn, sender, path, iface, method, params, invocation):
        ids = range(1, len(self.items) + 1)
        if method == "GetLayout":
            invocation.return_value(self._layout())
        elif method == "GetGroupProperties":
            wanted = params.unpack()[0] or list(ids)
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (
                [(i, self._item_props(i)) for i in wanted if i in ids],)))
        elif method == "GetProperty":
            i, name = params.unpack()[:2]
            prop = self._item_props(i).get(name) if i in ids else None
            invocation.return_value(GLib.Variant("(v)", (prop or GLib.Variant("s", ""),)))
        elif method == "Event":
            i, event = params.unpack()[:2]
            self._clicked(i, event)
            invocation.return_value(None)
        elif method == "EventGroup":
            for i, event, _data, _ts in params.unpack()[0]:
                self._clicked(i, event)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _clicked(self, idx: int, event: str):
        if event == "clicked" and 1 <= idx <= len(self.items) and self.items[idx - 1]:
            GLib.idle_add(self._safe, self.items[idx - 1][1])

    @staticmethod
    def _safe(fn):
        try:
            fn()
        except Exception as e:
            print(f"tray: action failed: {e}", file=sys.stderr)
        return False
