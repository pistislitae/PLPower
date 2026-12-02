"""Indikator StatusNotifierItem/AppIndicator untuk desktop non-GNOME.

GNOME Shell ditangani oleh ekstensi PLPower tersendiri karena GTK3 dan GTK4
tidak dapat dimuat bersama dalam satu proses, dan GNOME tidak menyediakan
system tray secara native.
"""

from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import sys
from pathlib import Path

from . import __version__
from .core import MODE_LABELS, ConservationController, PowerManager, PowerMode
from .notify import Notifier, conservation_notification, profile_notification


def launcher_command() -> list[str]:
    configured = os.environ.get("PLPOWER_LAUNCHER")
    if configured and os.access(configured, os.X_OK):
        return [configured]

    user_launcher = Path.home() / ".local" / "bin" / "plpower"
    if user_launcher.is_file() and os.access(user_launcher, os.X_OK):
        return [str(user_launcher)]

    current = Path(sys.argv[0]).resolve()
    if current.is_file() and os.access(current, os.X_OK):
        return [str(current)]

    return [sys.executable, "-m", "plpower"]


def run_tray() -> int:
    if os.environ.get("FLATPAK_ID") == "id.plpower.PLPower":
        from .sni import run_sni

        return run_sni()
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AppIndicator
        except (ImportError, ValueError):
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3 as AppIndicator
        from gi.repository import GLib, Gtk
    except (ImportError, ValueError) as exc:
        print(
            "Dependensi indikator belum lengkap. Pasang AyatanaAppIndicator3 "
            f"atau AppIndicator3.\nDetail: {exc}",
            file=sys.stderr,
        )
        return 2

    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".cache")))
    try:
        runtime_dir.mkdir(parents=True, exist_ok=True)
        lock_handle = (runtime_dir / "plpower-tray.lock").open("w", encoding="utf-8")
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError):
        print("Indikator PLPower sudah berjalan.")
        return 0

    class PLPowerTray:
        def __init__(self) -> None:
            self.power = PowerManager()
            self.conservation = ConservationController()
            self.notifier = Notifier()
            self.indicator = AppIndicator.Indicator.new(
                "plpower-indicator",
                "battery-good-symbolic",
                AppIndicator.IndicatorCategory.HARDWARE,
            )
            self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
            self.indicator.set_title("PLPower")
            self.indicator.set_menu(self.build_menu())
            self.refresh()
            GLib.timeout_add_seconds(20, self.refresh)

        def build_menu(self) -> Gtk.Menu:
            menu = Gtk.Menu()

            self.status_item = Gtk.MenuItem(label=f"PLPower {__version__}")
            self.status_item.set_sensitive(False)
            menu.append(self.status_item)
            menu.append(Gtk.SeparatorMenuItem())

            open_item = Gtk.MenuItem(label="Buka Panel Kontrol")
            open_item.connect("activate", self.open_gui)
            menu.append(open_item)
            menu.append(Gtk.SeparatorMenuItem())

            self.profile_items: dict[PowerMode, Gtk.MenuItem] = {}
            for mode, label in (
                (PowerMode.POWER_SAVER, "Mode Hemat Daya"),
                (PowerMode.BALANCED, "Mode Seimbang"),
                (PowerMode.PERFORMANCE, "Mode Performa"),
            ):
                item = Gtk.MenuItem(label=label)
                item.connect("activate", self.on_profile_selected, mode)
                menu.append(item)
                self.profile_items[mode] = item

            menu.append(Gtk.SeparatorMenuItem())
            self.limit_60_item = Gtk.MenuItem(label="Batas Cas 60%")
            self.limit_60_item.connect("activate", self.on_limit_selected, 60)
            menu.append(self.limit_60_item)

            self.limit_100_item = Gtk.MenuItem(label="Batas Cas 100%")
            self.limit_100_item.connect("activate", self.on_limit_selected, 100)
            menu.append(self.limit_100_item)

            menu.append(Gtk.SeparatorMenuItem())
            test_item = Gtk.MenuItem(label="Tes Notifikasi")
            test_item.connect("activate", self.on_test_notification)
            menu.append(test_item)

            quit_item = Gtk.MenuItem(label="Keluar dari Bar")
            quit_item.connect("activate", lambda _item: Gtk.main_quit())
            menu.append(quit_item)

            menu.show_all()
            return menu

        def open_gui(self, _item: Gtk.MenuItem) -> None:
            subprocess.Popen(
                [*launcher_command(), "gui"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        def on_profile_selected(self, _item: Gtk.MenuItem, mode: PowerMode) -> None:
            result = self.power.set_mode(mode)
            if result.success:
                self.notifier.send(*profile_notification(mode))
            else:
                self.notifier.send("PLPower: perubahan profil gagal", result.message)
            self.refresh()

        def on_limit_selected(self, _item: Gtk.MenuItem, limit: int) -> None:
            result = self.conservation.set_limit(limit)
            if result.success:
                self.notifier.send(*conservation_notification(limit))
            else:
                self.notifier.send("PLPower: perubahan batas cas gagal", result.message)
            self.refresh()

        def on_test_notification(self, _item: Gtk.MenuItem) -> None:
            self.notifier.send(
                "PLPower siap",
                "Notifikasi desktop berhasil ditampilkan.",
                "id.plpower.PLPower",
            )

        def refresh(self) -> bool:
            status = self.power.get_mode()
            mode_label = MODE_LABELS[status] if status else "Tidak diketahui"
            battery = self.conservation.status()
            limit_label = (
                f" • Batas {battery.limit}%"
                if battery.supported and battery.limit is not None
                else ""
            )
            self.status_item.set_label(f"PLPower: {mode_label}{limit_label}")

            for mode, item in self.profile_items.items():
                marker = "● " if status == mode else ""
                item.set_label(f"{marker}{MODE_LABELS[mode]}")

            supported = battery.supported
            self.limit_60_item.set_sensitive(supported)
            self.limit_100_item.set_sensitive(supported)

            icon = "battery-good-symbolic"
            if battery.enabled:
                icon = "battery-good-charging-symbolic"
            self.indicator.set_icon_full(icon, "PLPower")
            return True

    def quit_handler() -> bool:
        Gtk.main_quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, quit_handler)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, quit_handler)

    PLPowerTray()
    Gtk.main()
    return 0
