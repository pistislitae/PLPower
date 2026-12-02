"""Optional root-owned, Polkit-authorized system-bus battery service.

No supplied paths, commands or arbitrary percentages are accepted. Install only
on the host, never inside Flatpak. Read operations contain no serial numbers.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
from dataclasses import asdict

from .core import (
    ConservationController,
    OperationResult,
    read_battery,
    read_conservation,
    read_cpu_temperature,
)

BUS = "id.plpower.Host"
PATH = "/id/plpower/Host"
ACTION = "id.plpower.Host.set-limit"
XML = """<node><interface name="id.plpower.Host">
<method name="GetTelemetry"><arg type="s" direction="out"/></method>
<method name="SetLimit"><arg type="u" direction="in"/>
<arg type="b" direction="out"/><arg type="s" direction="out"/></method>
</interface></node>"""


def authorized(sender: str) -> bool:
    if not sender.startswith(":"):
        return False
    try:
        result = subprocess.run(
            [
                "/usr/bin/pkcheck",
                "--action-id",
                ACTION,
                "--system-bus-name",
                sender,
                "--allow-user-interaction",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def set_limit_for_sender(sender: str, limit: int) -> OperationResult:
    if type(limit) is not int or limit not in (60, 100):
        return OperationResult(False, "Batas tidak valid.")
    if not authorized(sender):
        return OperationResult(False, "Otorisasi admin ditolak.")
    return ConservationController().set_limit(limit)


def telemetry() -> str:
    return json.dumps(
        {
            "battery": asdict(read_battery()),
            "cpu_temp_c": read_cpu_temperature(),
            "conservation": asdict(read_conservation()),
        }
    )


def main() -> int:
    if os.geteuid() != 0 or os.environ.get("FLATPAK_ID"):
        raise SystemExit("Host service must run as root on the host, not in Flatpak.")
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    node = Gio.DBusNodeInfo.new_for_xml(XML)

    def method(connection, sender, path, interface, name, parameters, invocation):
        try:
            if name == "GetTelemetry":
                invocation.return_value(GLib.Variant("(s)", (telemetry(),)))
            elif name == "SetLimit":
                limit = parameters.unpack()[0]
                result = set_limit_for_sender(invocation.get_sender(), limit)
                invocation.return_value(GLib.Variant("(bs)", (result.success, result.message)))
            else:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", name)
        except (OSError, ValueError) as exc:
            invocation.return_dbus_error("id.plpower.Host.Failed", str(exc))

    registration = bus.register_object(PATH, node.interfaces[0], method, None, None)
    loop = GLib.MainLoop()

    # Do not replace an existing owner; a duplicate service must fail closed.
    def lost(*_args):
        loop.quit()

    owner = Gio.bus_own_name_on_connection(bus, BUS, Gio.BusNameOwnerFlags.NONE, None, lost)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (loop.quit(), False)[1])
    try:
        loop.run()
    finally:
        Gio.bus_unown_name(owner)
        bus.unregister_object(registration)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
