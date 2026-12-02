"""Test portal notifications and real SNI/dbusmenu traffic using mock services.

Execute in a private session bus. --flatpak exercises installed sandbox clients.
The power API test uses only a PRIVATE bus, never changes host power profiles.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    from plpower.core import PowerMode
    from plpower.notify import Notifier
    from plpower.sandbox import PPD_ENDPOINTS, DBusPowerBackend

    parser = argparse.ArgumentParser()
    parser.add_argument("--flatpak", action="store_true")
    args = parser.parse_args()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    errors = []
    children = []
    state = {
        "profile": "balanced",
        "portal": False,
        "portal_fail": False,
        "direct": False,
        "sni": None,
    }
    registrations = []
    registered = threading.Event()

    def own(name):
        bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "RequestName",
            GLib.Variant("(su)", (name, 0)),
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )

    portal_xml = """<node><interface name="org.freedesktop.portal.Notification">
    <method name="AddNotification"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/></method>
    </interface></node>"""

    def portal_method(connection, sender, path, interface, method, params, invocation):
        if state["portal_fail"]:
            invocation.return_dbus_error(
                "org.freedesktop.portal.Error.Failed", "No notification backend"
            )
            return
        data = params.unpack()
        if not data[1].get("title"):
            errors.append("missing portal notification title")
        state["portal"] = True
        invocation.return_value(None)

    own("org.freedesktop.portal.Desktop")
    registrations.append(
        bus.register_object(
            "/org/freedesktop/portal/desktop",
            Gio.DBusNodeInfo.new_for_xml(portal_xml).interfaces[0],
            portal_method,
            None,
            None,
        )
    )

    direct_xml = """<node><interface name="org.freedesktop.Notifications"><method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method></interface></node>"""

    def direct_method(connection, sender, path, interface, method, params, invocation):
        state["direct"] = bool(params.unpack()[3])
        invocation.return_value(GLib.Variant("(u)", (1,)))

    own("org.freedesktop.Notifications")
    registrations.append(
        bus.register_object(
            "/org/freedesktop/Notifications",
            Gio.DBusNodeInfo.new_for_xml(direct_xml).interfaces[0],
            direct_method,
            None,
            None,
        )
    )

    watcher_xml = """<node><interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
    </interface></node>"""

    def watcher_method(connection, sender, path, interface, method, params, invocation):
        state["sni"] = (sender, params.unpack()[0])
        registered.set()
        invocation.return_value(None)

    own("org.kde.StatusNotifierWatcher")
    registrations.append(
        bus.register_object(
            "/StatusNotifierWatcher",
            Gio.DBusNodeInfo.new_for_xml(watcher_xml).interfaces[0],
            watcher_method,
            None,
            None,
        )
    )

    # Match the real Properties signatures, including nested variants.
    power_xml = """<node><interface name="org.freedesktop.DBus.Properties">
    <method name="Get"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
    <method name="Set"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/></method>
    </interface></node>"""

    def power_method(connection, sender, path, interface, method, params, invocation):
        values = params.unpack()
        if method == "Get":
            value = (
                GLib.Variant("s", state["profile"])
                if values[1] == "ActiveProfile"
                else GLib.Variant(
                    "aa{sv}",
                    [
                        {"Profile": GLib.Variant("s", p)}
                        for p in ["balanced", "power-saver", "performance"]
                    ],
                )
            )
            invocation.return_value(GLib.Variant("(v)", (value,)))
        else:
            state["profile"] = values[2]
            invocation.return_value(None)

    endpoint = PPD_ENDPOINTS[0]
    own(endpoint[0])
    registrations.append(
        bus.register_object(
            endpoint[1],
            Gio.DBusNodeInfo.new_for_xml(power_xml).interfaces[0],
            power_method,
            None,
            None,
        )
    )

    def worker():
        try:
            os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
            backend = DBusPowerBackend()
            assert backend.set_mode(PowerMode.POWER_SAVER).success
            assert state["profile"] == "power-saver"
            print("PowerProfiles D-Bus variant encoding and verification (mock service): PASS")
            if args.flatpak:
                result = subprocess.run(
                    ["flatpak", "run", "id.plpower.PLPower", "notify-test"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                assert result.returncode == 0, result.stderr
            else:
                os.environ["FLATPAK_ID"] = "id.plpower.PLPower"
                assert Notifier().send("PLPower test", "Portal payload test").success
            assert state["portal"], "No portal notification received"
            print("Notification portal round-trip (mock service): PASS")
            state["portal_fail"] = True
            if args.flatpak:
                fallback = subprocess.run(
                    ["flatpak", "run", "id.plpower.PLPower", "notify-test"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                assert fallback.returncode == 0, fallback.stderr
            else:
                assert Notifier().send("Fallback test", "Portal unavailable").success
            assert state["direct"], "No freedesktop Notifications fallback received"
            print("Portal unavailable -> freedesktop notification fallback (mock service): PASS")
            if args.flatpak:
                own("id.plpower.PLPower.GnomeIndicator")
                session_result = subprocess.run(
                    ["flatpak", "run", "id.plpower.PLPower", "session", "--json"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                assert session_result.returncode == 0, session_result.stderr
                assert json.loads(session_result.stdout)["startup_action"] == "extension"
                bus.call_sync(
                    "org.freedesktop.DBus",
                    "/org/freedesktop/DBus",
                    "org.freedesktop.DBus",
                    "ReleaseName",
                    GLib.Variant("(s)", ("id.plpower.PLPower.GnomeIndicator",)),
                    None,
                    Gio.DBusCallFlags.NONE,
                    2000,
                    None,
                )
                print(
                    "GNOME indicator capability visible through Flatpak D-Bus filter (mock): PASS"
                )
                child = subprocess.Popen(["flatpak", "run", "id.plpower.PLPower", "tray"])
            else:
                child = subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        "from plpower.sni import run_sni; raise SystemExit(run_sni())",
                    ],
                    cwd=ROOT,
                )
            children.append(child)
            assert registered.wait(8), "SNI failed to register"
            sender, path = state["sni"]
            assert path == "/StatusNotifierItem"
            pixmaps = bus.call_sync(
                sender,
                "/StatusNotifierItem",
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", "IconPixmap")),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            ).unpack()[0]
            assert pixmaps and len(pixmaps[0][2]) == pixmaps[0][0] * pixmaps[0][1] * 4
            registered.clear()
            bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ReleaseName",
                GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            own("org.kde.StatusNotifierWatcher")
            assert registered.wait(5), "SNI did not re-register after watcher restart"
            print("SNI ARGB icon pixmap and watcher restart recovery (mock watcher): PASS")
            reply = bus.call_sync(
                sender,
                "/Menu",
                "com.canonical.dbusmenu",
                "GetLayout",
                GLib.Variant("(iias)", (0, -1, [])),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            ).unpack()
            assert len(reply[1][2]) == 8, reply
            bus.call_sync(
                sender,
                "/Menu",
                "com.canonical.dbusmenu",
                "Event",
                GLib.Variant("(isvu)", (8, "clicked", GLib.Variant("s", ""), 0)),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            assert child.wait(timeout=5) == 0
            print("SNI registration, dbusmenu layout and quit event (mock watcher): PASS")
        except Exception as exc:
            errors.append(str(exc))
        finally:
            for child in children:
                if child.poll() is None:
                    child.send_signal(signal.SIGTERM)
                    child.wait(timeout=5)
            GLib.idle_add(loop.quit)

    thread = threading.Thread(target=worker)
    thread.start()
    loop.run()
    thread.join(timeout=10)
    for registration in registrations:
        bus.unregister_object(registration)
    assert not errors, errors


if __name__ == "__main__":
    main()
