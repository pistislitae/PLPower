"""Capability-based desktop integration; no hardcoded DE/WM allowlist."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Mapping

SNI_WATCHER = "org.kde.StatusNotifierWatcher"
GNOME_INDICATOR = "id.plpower.PLPower.GnomeIndicator"
PORTAL = "org.freedesktop.portal.Desktop"
NOTIFICATIONS = "org.freedesktop.Notifications"


@dataclass(frozen=True)
class SessionCapabilities:
    desktop: str
    session_type: str
    display_backend: str | None
    tray_running: bool
    gnome_indicator_running: bool
    portal_running: bool
    notifications_running: bool
    bus_error: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def session_bus_names() -> tuple[set[str], str | None]:
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            1500,
            None,
        )
        return set(reply.unpack()[0]), None
    except Exception as exc:
        # GI may be absent for the native, standard-library-only CLI.
        return set(), str(exc)


def capabilities(
    env: Mapping[str, str] | None = None,
    names: set[str] | None = None,
    bus_error: str | None = None,
) -> SessionCapabilities:
    environment = os.environ if env is None else env
    if names is None:
        names, bus_error = session_bus_names()
    display = (
        "wayland"
        if environment.get("WAYLAND_DISPLAY")
        else "x11"
        if environment.get("DISPLAY")
        else None
    )
    return SessionCapabilities(
        environment.get("XDG_CURRENT_DESKTOP", "unknown / standalone WM"),
        environment.get("XDG_SESSION_TYPE", "unknown"),
        display,
        SNI_WATCHER in names,
        GNOME_INDICATOR in names,
        PORTAL in names,
        NOTIFICATIONS in names,
        bus_error,
    )


def startup_action(session: SessionCapabilities) -> str:
    """Choose a visible entry point, not an invisible failed tray process."""
    if session.gnome_indicator_running:
        return "extension"
    if session.tray_running:
        return "tray"
    if session.display_backend:
        return "gui"
    return "unavailable"


def panel_payload(status: dict[str, object]) -> dict[str, object]:
    """One-shot, standard-library panel output for Waybar/Polybar/Eww/AGS."""
    mode = status.get("mode")
    label = status.get("mode_label") or "Profil tidak tersedia"
    battery = status.get("battery")
    capacity = battery.get("capacity") if isinstance(battery, dict) else None
    suffix = f" {capacity}%" if type(capacity) is int else ""
    css_class = (
        mode if isinstance(mode, str) and mode in {"hemat", "normal", "performa"} else "unavailable"
    )
    return {
        "text": "PLPower" + suffix,
        "tooltip": f"PLPower — {label}",
        "class": css_class,
        "alt": css_class,
    }
