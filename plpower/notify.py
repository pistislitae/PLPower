"""Notifikasi desktop melalui freedesktop Notifications.

Implementasi utama memakai D-Bus dari GIO sehingga tidak bergantung pada
perintah notify-send. Jika GIO tidak tersedia, notify-send dipakai sebagai
fallback. Kegagalan notifikasi tidak pernah menggagalkan operasi daya.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from . import APP_ID, APP_NAME


@dataclass(frozen=True)
class NotificationResult:
    success: bool
    message: str = ""


class Notifier:
    def __init__(self, app_name: str = APP_NAME, app_id: str = APP_ID) -> None:
        self.app_name = app_name
        self.app_id = app_id

    def send(
        self,
        summary: str,
        body: str,
        icon: str = "battery-good-symbolic",
        expire_timeout: int = -1,
    ) -> NotificationResult:
        gio_result = self._send_with_gio(summary, body, icon, expire_timeout)
        if gio_result.success:
            return gio_result

        fallback_result = self._send_with_notify_send(summary, body, icon)
        if fallback_result.success:
            return fallback_result

        message = gio_result.message
        if fallback_result.message:
            message = f"{message}; fallback: {fallback_result.message}"
        return NotificationResult(False, message)

    def _send_with_gio(
        self, summary: str, body: str, icon: str, expire_timeout: int
    ) -> NotificationResult:
        portal_error = ""
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            if os.environ.get("FLATPAK_ID") == self.app_id:
                parameters = GLib.Variant(
                    "(sa{sv})",
                    (
                        "plpower-status",
                        {
                            "title": GLib.Variant("s", summary),
                            "body": GLib.Variant("s", body),
                            "icon": Gio.ThemedIcon.new(icon).serialize(),
                        },
                    ),
                )
                try:
                    bus.call_sync(
                        "org.freedesktop.portal.Desktop",
                        "/org/freedesktop/portal/desktop",
                        "org.freedesktop.portal.Notification",
                        "AddNotification",
                        parameters,
                        None,
                        Gio.DBusCallFlags.NONE,
                        3000,
                        None,
                    )
                except GLib.Error as exc:
                    # Bare compositors may have dunst/mako but no portal backend.
                    portal_error = str(exc)
                else:
                    return NotificationResult(True)
            hints = {
                "desktop-entry": GLib.Variant("s", self.app_id),
            }
            parameters = GLib.Variant(
                "(susssasa{sv}i)",
                (
                    self.app_name,
                    0,
                    icon,
                    summary,
                    body,
                    [],
                    hints,
                    expire_timeout,
                ),
            )
            bus.call_sync(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                parameters,
                None,
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            return NotificationResult(True)
        except Exception as exc:  # D-Bus/GIO dapat gagal karena sesi headless.
            detail = f"Portal: {portal_error}; D-Bus: {exc}" if portal_error else str(exc)
            return NotificationResult(False, detail)

    def _send_with_notify_send(self, summary: str, body: str, icon: str) -> NotificationResult:
        executable = shutil.which("notify-send")
        if not executable:
            return NotificationResult(False, "notify-send tidak ditemukan")
        try:
            result = subprocess.run(
                [executable, "-a", self.app_name, "-i", icon, summary, body],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return NotificationResult(False, str(exc))
        if result.returncode != 0:
            return NotificationResult(
                False,
                (result.stderr or result.stdout or "notify-send gagal").strip(),
            )
        return NotificationResult(True)


def profile_notification(mode) -> tuple[str, str, str]:
    """Judul, isi, dan ikon untuk notifikasi perubahan profil."""

    notifications = {
        "hemat": (
            "Mode Hemat Daya Aktif",
            "Profil hemat daya diminta untuk mengutamakan efisiensi sistem.",
            "battery-level-30-symbolic",
        ),
        "normal": (
            "Mode Seimbang Aktif",
            "Performa dan efisiensi daya diatur secara otomatis.",
            "battery-good-symbolic",
        ),
        "performa": (
            "Mode Performa Aktif",
            "Sistem diprioritaskan untuk beban kerja berat.",
            "utilities-system-monitor-symbolic",
        ),
    }
    return notifications.get(
        getattr(mode, "value", mode),
        ("Profil Daya Berubah", "Profil daya telah diperbarui.", "battery-good-symbolic"),
    )


def conservation_notification(limit: int) -> tuple[str, str, str]:
    if limit == 60:
        return (
            "Batas Cas 60% Aktif",
            "Pengisian dibatasi untuk membantu menjaga umur baterai.",
            "battery-caution-charging-symbolic",
        )
    return (
        "Batas Cas 100% Aktif",
        "Baterai dapat diisi hingga penuh.",
        "battery-full-charged-symbolic",
    )
