"""D-Bus adapters for Flatpak. No shell, host spawn, or writable host mounts."""

from __future__ import annotations

import json
from typing import Callable

from .core import (
    MODE_LABELS,
    BatteryStatus,
    ConservationStatus,
    OperationResult,
    PowerMode,
    SystemStatus,
)

HOST_NAME = "id.plpower.Host"
HOST_PATH = "/id/plpower/Host"
PROPERTIES = "org.freedesktop.DBus.Properties"
PPD_ENDPOINTS = (
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)
PPD_MODES = {
    "power-saver": PowerMode.POWER_SAVER,
    "balanced": PowerMode.BALANCED,
    "performance": PowerMode.PERFORMANCE,
}
TUNED_MODES = {
    "powersave": PowerMode.POWER_SAVER,
    "balanced": PowerMode.BALANCED,
    "throughput-performance": PowerMode.PERFORMANCE,
    "latency-performance": PowerMode.PERFORMANCE,
}
# Callable injected by tests; the production transport always uses the system bus.
Transport = Callable[[str, str, str, str, str | None, tuple], tuple]


class BusError(RuntimeError):
    """A missing/denied host service, not a successful hardware operation."""


def system_call(
    name: str,
    path: str,
    interface: str,
    method: str,
    signature: str | None = None,
    values: tuple = (),
) -> tuple:
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        if signature == "(ssv)":
            values = (values[0], values[1], GLib.Variant("s", values[2]))
        reply = connection.call_sync(
            name,
            path,
            interface,
            method,
            GLib.Variant(signature, values) if signature else None,
            None,
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
            65000 if method in {"Set", "SetLimit", "switch_profile"} else 3000,
            None,
        )
        return reply.unpack()
    except (ImportError, ValueError, RuntimeError) as exc:
        raise BusError(str(exc)) from exc
    except Exception as exc:
        # GLib.Error is only available after GI was imported.
        raise BusError(str(exc)) from exc


class DBusPowerBackend:
    def __init__(self, call: Transport = system_call) -> None:
        self.call = call
        self.name: str | None = None
        self.endpoint: tuple[str, str] | None = None
        self.last_error = ""
        for endpoint in PPD_ENDPOINTS:
            try:
                value = self._ppd_get(endpoint, "ActiveProfile")
                if value in PPD_MODES:
                    self.endpoint = endpoint
                    self.name = "power-profiles D-Bus (PPD / tuned-ppd)"
                    return
            except BusError as exc:
                self.last_error = str(exc)
        try:
            profile = call(
                "com.redhat.tuned", "/Tuned", "com.redhat.tuned.control", "active_profile", None, ()
            )[0]
            if profile:
                self.name = "tuned D-Bus"
        except BusError as exc:
            self.last_error = str(exc)

    def _ppd_get(self, endpoint: tuple[str, str], prop: str):
        return self.call(endpoint[0], endpoint[1], PROPERTIES, "Get", "(ss)", (endpoint[0], prop))[
            0
        ]

    def get_mode(self) -> PowerMode | None:
        try:
            if self.endpoint:
                return PPD_MODES.get(self._ppd_get(self.endpoint, "ActiveProfile"))
            if self.name:
                profile = self.call(
                    "com.redhat.tuned",
                    "/Tuned",
                    "com.redhat.tuned.control",
                    "active_profile",
                    None,
                    (),
                )[0]
                return TUNED_MODES.get(profile)
        except BusError as exc:
            self.last_error = str(exc)
        return None

    def set_mode(self, mode: PowerMode) -> OperationResult:
        if not isinstance(mode, PowerMode):
            return OperationResult(False, "Profil tidak valid.")
        try:
            if self.endpoint:
                profile = next(key for key, value in PPD_MODES.items() if value == mode)
                available = self._ppd_get(self.endpoint, "Profiles")
                if profile not in [item.get("Profile") for item in available]:
                    return OperationResult(False, "Profil tidak tersedia pada perangkat ini.")
                # A nested variant is required for Properties.Set.
                self.call(
                    self.endpoint[0],
                    self.endpoint[1],
                    PROPERTIES,
                    "Set",
                    "(ssv)",
                    (self.endpoint[0], "ActiveProfile", profile),
                )
            elif self.name:
                profile = {
                    PowerMode.POWER_SAVER: "powersave",
                    PowerMode.BALANCED: "balanced",
                    PowerMode.PERFORMANCE: "throughput-performance",
                }[mode]
                reply = self.call(
                    "com.redhat.tuned",
                    "/Tuned",
                    "com.redhat.tuned.control",
                    "switch_profile",
                    "(s)",
                    (profile,),
                )
                success, message = reply[0]
                if not success:
                    return OperationResult(False, message)
            else:
                return OperationResult(False, "Tidak ada layanan daya host yang dapat diakses.")
            if self.get_mode() != mode:
                return OperationResult(False, "Host belum mengonfirmasi profil yang diminta.")
            return OperationResult(True, f"Profil daya diubah ke {MODE_LABELS[mode]}.")
        except BusError as exc:
            return OperationResult(False, str(exc))


def upower_battery(call: Transport = system_call) -> BatteryStatus:
    try:
        paths = call(
            "org.freedesktop.UPower",
            "/org/freedesktop/UPower",
            "org.freedesktop.UPower",
            "EnumerateDevices",
            None,
            (),
        )[0]
        for path in paths:
            data = call(
                "org.freedesktop.UPower",
                path,
                PROPERTIES,
                "GetAll",
                "(s)",
                ("org.freedesktop.UPower.Device",),
            )[0]
            if data.get("Type") != 2 or not data.get("PowerSupply") or not data.get("IsPresent"):
                continue
            states = {
                1: "Charging",
                2: "Discharging",
                3: "Empty",
                4: "Fully charged",
                5: "Pending charge",
                6: "Pending discharge",
            }
            cycles = data.get("ChargeCycles", -1)
            return BatteryStatus(
                True,
                data.get("NativePath"),
                max(0, min(100, round(data["Percentage"]))),
                states.get(data.get("State"), "Unknown"),
                cycles if cycles >= 0 else None,
            )
    except (BusError, KeyError, TypeError, ValueError):
        return BatteryStatus()
    return BatteryStatus()


class HostController:
    def __init__(self, call: Transport = system_call) -> None:
        self.call = call
        self.last_error = ""

    def telemetry(self) -> tuple[BatteryStatus, float | None, ConservationStatus]:
        try:
            data = json.loads(
                self.call(HOST_NAME, HOST_PATH, HOST_NAME, "GetTelemetry", None, ())[0]
            )
            return (
                BatteryStatus(**data["battery"]),
                data["cpu_temp_c"],
                ConservationStatus(**data["conservation"]),
            )
        except (BusError, KeyError, ValueError, TypeError) as exc:
            self.last_error = str(exc)
            return (
                upower_battery(self.call),
                None,
                ConservationStatus(
                    error="Integrasi host belum tersedia atau tidak dapat diakses; dukungan batas cas belum dapat diperiksa."
                ),
            )

    def status(self) -> ConservationStatus:
        return self.telemetry()[2]

    def set_limit(self, limit: int) -> OperationResult:
        if type(limit) is not int or limit not in (60, 100):
            return OperationResult(False, "Batas cas hanya boleh 60 atau 100 persen.")
        try:
            success, message = self.call(
                HOST_NAME, HOST_PATH, HOST_NAME, "SetLimit", "(u)", (limit,)
            )
            return OperationResult(success, message)
        except BusError as exc:
            return OperationResult(False, "Integrasi host diperlukan untuk batas cas. " + str(exc))


def sandbox_status(manager=None) -> SystemStatus:
    power = manager or DBusPowerBackend()
    # PowerManager and DBusPowerBackend both expose get_mode; normalize name.
    backend = getattr(power, "backend_name", None) if manager else power.name
    battery, temperature, conservation = HostController().telemetry()
    return SystemStatus(backend, power.get_mode(), battery, temperature, conservation)
