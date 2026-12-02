"""StatusNotifierItem + dbusmenu using GIO only (no GTK3 in Flatpak)."""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/>
<property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="WindowId" type="u" access="read"/>
<property name="OverlayIconName" type="s" access="read"/>
<property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
<property name="AttentionIconName" type="s" access="read"/>
<property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/>
<property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""
MENU_XML = """<node><interface name="com.canonical.dbusmenu">
<property name="Version" type="u" access="read"/>
<property name="TextDirection" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconThemePath" type="as" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
</interface></node>"""
ITEMS = {
    1: ("Buka PLPower", "gui"),
    2: ("Hemat Daya", "hemat"),
    3: ("Seimbang", "normal"),
    4: ("Performa", "performa"),
    5: ("Batas cas sekitar 60%", "cas60"),
    6: ("Batas cas 100%", "cas100"),
    7: ("Tes Notifikasi", "notify-test"),
    8: ("Keluar dari tray", "quit"),
}


def run_sni() -> int:
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    from .notify import Notifier

    pixmaps = []
    icon = Path("/app/share/icons/hicolor/64x64/apps/id.plpower.PLPower.png")
    if not icon.is_file():
        icon = Path(__file__).resolve().parents[1] / "data/icons/64x64/id.plpower.PLPower.png"
    if icon.is_file():
        try:
            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf

            image = GdkPixbuf.Pixbuf.new_from_file(str(icon))
            pixels = image.get_pixels()
            channels, stride = image.get_n_channels(), image.get_rowstride()
            argb = bytearray()
            for y in range(image.get_height()):
                for x in range(image.get_width()):
                    offset = y * stride + x * channels
                    red, green, blue = pixels[offset : offset + 3]
                    alpha = pixels[offset + 3] if channels == 4 else 255
                    argb.extend((alpha, red, green, blue))
            pixmaps = [(image.get_width(), image.get_height(), bytes(argb))]
        except (ImportError, ValueError, GLib.Error) as exc:
            print("SNI pixmap fallback unavailable: " + str(exc), file=sys.stderr)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    name_reply = bus.call_sync(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "RequestName",
        GLib.Variant("(su)", ("id.plpower.PLPower.Indicator", 4)),
        None,
        Gio.DBusCallFlags.NONE,
        2000,
        None,
    ).unpack()[0]
    if name_reply != 1:
        print("PLPower indicator is already running.")
        return 0
    loop = GLib.MainLoop()
    registrations = []

    def activate(item_id):
        if item_id not in ITEMS:
            return
        command = ITEMS[item_id][1]
        if command == "quit":
            # Leave time to flush the dbusmenu Event reply before disconnecting.
            GLib.timeout_add(100, lambda: (loop.quit(), False)[1])
            return
        child = Gio.Subprocess.new(
            (
                ["/app/bin/plpower", command]
                if os.environ.get("FLATPAK_ID")
                else [sys.executable, "-m", "plpower", command]
            ),
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
        )

        def finished(source, result):
            try:
                _, _, stderr = source.communicate_utf8_finish(result)
                if not source.get_successful():
                    Notifier().send("PLPower: operasi gagal", stderr.strip())
            except GLib.Error as exc:
                Notifier().send("PLPower: operasi gagal", str(exc))

        child.communicate_utf8_async(None, None, finished)

    def props(item_id):
        if item_id == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        if item_id not in ITEMS:
            raise ValueError("Unknown menu item")
        return {
            "label": GLib.Variant("s", ITEMS[item_id][0]),
            "enabled": GLib.Variant("b", True),
            "visible": GLib.Variant("b", True),
        }

    def menu_method(conn, sender, path, interface, method, parameters, invocation):
        args = parameters.unpack()
        try:
            if method == "GetLayout":
                parent, depth, _names = args
                children = []
                if parent == 0 and depth != 0:
                    children = [GLib.Variant("(ia{sv}av)", (i, props(i), [])) for i in ITEMS]
                invocation.return_value(
                    GLib.Variant("(u(ia{sv}av))", (1, (parent, props(parent), children)))
                )
            elif method == "AboutToShow":
                invocation.return_value(GLib.Variant("(b)", (False,)))
            elif method == "Event":
                if args[1] == "clicked":
                    activate(args[0])
                invocation.return_value(None)
            elif method == "EventGroup":
                errors = []
                for item, event, _data, _timestamp in args[0]:
                    if item not in ITEMS:
                        errors.append(item)
                    elif event == "clicked":
                        activate(item)
                invocation.return_value(GLib.Variant("(ai)", (errors,)))
            elif method == "GetGroupProperties":
                ids = args[0] or list(ITEMS)
                invocation.return_value(
                    GLib.Variant("(a(ia{sv}))", ([(i, props(i)) for i in ids],))
                )
            elif method == "GetProperty":
                invocation.return_value(GLib.Variant("(v)", (props(args[0])[args[1]],)))
            else:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        except (ValueError, KeyError, GLib.Error) as exc:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", str(exc))

    def sni_method(conn, sender, path, interface, method, parameters, invocation):
        if method in ("Activate", "SecondaryActivate"):
            activate(1)
        invocation.return_value(None)

    def property_get(conn, sender, path, interface, name):
        if interface == "org.kde.StatusNotifierItem":
            values = {
                "Category": ("s", "Hardware"),
                "Id": ("s", "plpower"),
                "Title": ("s", "PLPower"),
                "Status": ("s", "Active"),
                "IconName": ("s", "id.plpower.PLPower"),
                "IconPixmap": ("a(iiay)", pixmaps),
                "WindowId": ("u", 0),
                "OverlayIconName": ("s", ""),
                "OverlayIconPixmap": ("a(iiay)", []),
                "AttentionIconName": ("s", ""),
                "AttentionIconPixmap": ("a(iiay)", []),
                "ToolTip": (
                    "(sa(iiay)ss)",
                    ("id.plpower.PLPower", pixmaps, "PLPower", "Daya dan baterai"),
                ),
                "ItemIsMenu": ("b", True),
                "Menu": ("o", "/Menu"),
            }
        else:
            values = {
                "Version": ("u", 3),
                "TextDirection": ("s", "ltr"),
                "Status": ("s", "normal"),
                "IconThemePath": ("as", []),
            }
        signature, value = values[name]
        return GLib.Variant(signature, value)

    for path, xml, handler in (
        ("/StatusNotifierItem", SNI_XML, sni_method),
        ("/Menu", MENU_XML, menu_method),
    ):
        node = Gio.DBusNodeInfo.new_for_xml(xml)
        registrations.append(
            bus.register_object(path, node.interfaces[0], handler, property_get, None)
        )

    def watcher_changed(connection, sender, path, interface, signal_name, parameters):
        _name, _old_owner, new_owner = parameters.unpack()
        if not new_owner:
            return

        def completed(source, result):
            try:
                source.call_finish(result)
            except GLib.Error as exc:
                print("SNI re-registration failed: " + str(exc), file=sys.stderr)

        bus.call(
            "org.kde.StatusNotifierWatcher",
            "/StatusNotifierWatcher",
            "org.kde.StatusNotifierWatcher",
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", ("/StatusNotifierItem",)),
            None,
            Gio.DBusCallFlags.NONE,
            3000,
            None,
            completed,
        )

    subscription = bus.signal_subscribe(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        "org.kde.StatusNotifierWatcher",
        Gio.DBusSignalFlags.NONE,
        watcher_changed,
    )
    try:
        # Register the object path on our existing unique bus connection.
        bus.call_sync(
            "org.kde.StatusNotifierWatcher",
            "/StatusNotifierWatcher",
            "org.kde.StatusNotifierWatcher",
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", ("/StatusNotifierItem",)),
            None,
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (loop.quit(), False)[1])
        loop.run()
    except GLib.Error as exc:
        print(
            "StatusNotifier host tidak tersedia. Pada GNOME gunakan ekstensi host. " + str(exc),
            file=sys.stderr,
        )
        return 2
    finally:
        bus.signal_unsubscribe(subscription)
        for registration in registrations:
            bus.unregister_object(registration)
    return 0
