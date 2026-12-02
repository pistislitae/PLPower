"""Antarmuka grafis GTK4 + Libadwaita untuk PLPower."""

from __future__ import annotations

import os
import sys
import threading

from .core import (
    MODE_LABELS,
    ConservationController,
    PowerManager,
    PowerMode,
    SystemStatus,
    collect_status,
)
from .notify import Notifier, conservation_notification, profile_notification


def run_gui() -> int:
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print(
            "PLPower GUI membutuhkan sesi grafis. Gunakan 'plpower status' "
            "atau 'plpower --help' di terminal.",
            file=sys.stderr,
        )
        return 2

    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gio, GLib, Gtk
    except (ImportError, ValueError) as exc:
        print(
            "Dependensi GUI belum lengkap. Pasang PyGObject, GTK4, dan "
            f"Libadwaita lalu coba lagi.\nDetail: {exc}",
            file=sys.stderr,
        )
        return 2

    GLib.set_prgname("plpower")
    GLib.set_application_name("PLPower")

    class PLPowerWindow(Adw.ApplicationWindow):
        def __init__(self, app: Adw.Application) -> None:
            super().__init__(application=app, title="PLPower")
            self.set_default_size(470, 610)
            self.set_size_request(360, 480)

            self.power: PowerManager | None = None
            self._refreshing = False
            self._closed = False
            self.conservation = ConservationController()
            self.notifier = Notifier()
            self._updating = False
            self._busy = False
            self._refresh_source = 0

            header = Adw.HeaderBar()
            refresh_button = Gtk.Button(
                icon_name="view-refresh-symbolic",
                tooltip_text="Segarkan status",
            )
            refresh_button.connect("clicked", lambda _button: self.refresh_ui())
            header.pack_end(refresh_button)

            title = Adw.WindowTitle(title="PLPower", subtitle="Daya & baterai")
            header.set_title_widget(title)

            content = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=18,
                margin_top=18,
                margin_bottom=24,
                margin_start=18,
                margin_end=18,
            )

            status_group = Adw.PreferencesGroup(title="Status Perangkat")
            self.battery_row = Adw.ActionRow(
                title="Baterai",
                subtitle="Membaca status…",
            )
            self.battery_row.add_prefix(Gtk.Image.new_from_icon_name("battery-good-symbolic"))
            status_group.add(self.battery_row)

            self.temperature_row = Adw.ActionRow(
                title="Suhu Prosesor",
                subtitle="Membaca sensor…",
            )
            self.temperature_row.add_prefix(
                Gtk.Image.new_from_icon_name("sensors-temperature-symbolic")
            )
            status_group.add(self.temperature_row)

            self.backend_row = Adw.ActionRow(
                title="Backend Daya",
                subtitle="Mendeteksi…",
            )
            self.backend_row.add_prefix(
                Gtk.Image.new_from_icon_name("applications-system-symbolic")
            )
            status_group.add(self.backend_row)
            content.append(status_group)

            profile_group = Adw.PreferencesGroup(
                title="Profil Performa",
                description="Pilih keseimbangan antara kecepatan dan efisiensi.",
            )
            self.profile_buttons: dict[PowerMode, Gtk.CheckButton] = {}
            first_button: Gtk.CheckButton | None = None
            profile_rows = (
                (
                    PowerMode.POWER_SAVER,
                    "Hemat Daya",
                    "Untuk browsing, mengetik, dan baterai lebih awet",
                ),
                (
                    PowerMode.BALANCED,
                    "Seimbang",
                    "Otomatis menyesuaikan beban kerja harian",
                ),
                (
                    PowerMode.PERFORMANCE,
                    "Performa",
                    "Untuk kompilasi, editing, dan beban kerja berat",
                ),
            )
            for mode, title_text, subtitle in profile_rows:
                button = Gtk.CheckButton(sensitive=False)
                if first_button is None:
                    first_button = button
                else:
                    button.set_group(first_button)
                row = Adw.ActionRow(title=title_text, subtitle=subtitle)
                row.add_prefix(button)
                row.set_activatable_widget(button)
                button.connect("toggled", self.on_profile_toggled, mode)
                profile_group.add(row)
                self.profile_buttons[mode] = button
            content.append(profile_group)

            battery_group = Adw.PreferencesGroup(
                title="Perlindungan Baterai",
                description="Batas pengisian untuk penggunaan jangka panjang.",
            )
            self.conservation_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.conservation_row = Adw.ActionRow(
                title="Batas Pengisian 60%",
                subtitle="Mendeteksi dukungan perangkat…",
            )
            self.conservation_row.add_suffix(self.conservation_switch)
            self.conservation_row.set_activatable_widget(self.conservation_switch)
            self.conservation_switch.connect("notify::active", self.on_conservation_toggled)
            battery_group.add(self.conservation_row)
            content.append(battery_group)

            test_button = Gtk.Button(
                label="Kirim Notifikasi Percobaan",
                halign=Gtk.Align.CENTER,
            )
            test_button.add_css_class("pill")
            test_button.connect("clicked", self.on_test_notification)
            content.append(test_button)
            gallery_button = Gtk.Button(label="Lihat Screenshot Aplikasi", halign=Gtk.Align.CENTER)
            gallery_button.connect("clicked", self.on_screenshots)
            content.append(gallery_button)

            scrolled = Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER,
                vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            )
            scrolled.set_child(content)

            if hasattr(Adw, "ToolbarView"):
                toolbar_view = Adw.ToolbarView()
                toolbar_view.add_top_bar(header)
                toolbar_view.set_content(scrolled)
            else:  # Libadwaita < 1.4 (misalnya Ubuntu 22.04).
                toolbar_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                toolbar_view.append(header)
                scrolled.set_vexpand(True)
                toolbar_view.append(scrolled)

            self.toast_overlay = Adw.ToastOverlay()
            self.toast_overlay.set_child(toolbar_view)
            self.set_content(self.toast_overlay)

            self.refresh_ui()
            self._refresh_source = GLib.timeout_add_seconds(5, self.refresh_ui)
            self.connect("close-request", self.on_close_request)

        def show_toast(self, message: str) -> None:
            self.toast_overlay.add_toast(Adw.Toast.new(message))

        def on_close_request(self, _window: Adw.ApplicationWindow) -> bool:
            if self._busy:
                self.show_toast("Tunggu operasi daya selesai sebelum menutup.")
                return True
            self._closed = True
            if self._refresh_source:
                from gi.repository import GLib

                GLib.source_remove(self._refresh_source)
                self._refresh_source = 0
            return False

        def refresh_ui(self) -> bool:
            if self._busy or self._refreshing or self._closed:
                return True
            self._refreshing = True

            def worker() -> None:
                power = PowerManager()
                status = collect_status(manager=power)
                GLib.idle_add(self._apply_status, power, status)

            threading.Thread(target=worker, daemon=True).start()
            return True

        def _apply_status(self, power: PowerManager, status: SystemStatus) -> bool:
            self._refreshing = False
            if self._closed or self._busy:
                return False
            self.power = power
            self._updating = True
            try:
                if status.battery.present:
                    capacity = (
                        f"{status.battery.capacity}%"
                        if status.battery.capacity is not None
                        else "Kapasitas tidak diketahui"
                    )
                    cycle = (
                        str(status.battery.cycle_count)
                        if status.battery.cycle_count is not None
                        else "tidak tersedia"
                    )
                    self.battery_row.set_subtitle(
                        f"{capacity} • {status.battery.status} • Siklus: {cycle}"
                    )
                else:
                    self.battery_row.set_subtitle("Baterai tidak terdeteksi — mode desktop/AC")

                self.temperature_row.set_subtitle(
                    f"{status.cpu_temp_c:.1f} °C"
                    if status.cpu_temp_c is not None
                    else "Sensor suhu CPU tidak tersedia"
                )

                if status.backend:
                    mode_label = MODE_LABELS[status.mode] if status.mode else "profil tidak terbaca"
                    self.backend_row.set_subtitle(f"{status.backend} • {mode_label}")
                else:
                    self.backend_row.set_subtitle(
                        "Tidak ditemukan — pasang power-profiles-daemon atau tuned"
                    )

                for mode, button in self.profile_buttons.items():
                    button.set_sensitive(status.backend is not None)
                    button.set_active(status.mode == mode)

                conservation = status.conservation
                self.conservation_switch.set_sensitive(conservation.supported and not self._busy)
                if conservation.supported:
                    if conservation.kind == "conservation":
                        detail = "Conservation mode terdeteksi"
                    else:
                        detail = "Batas cas firmware terdeteksi"
                    self.conservation_row.set_subtitle(detail)
                    self.conservation_switch.set_active(
                        conservation.limit == 60 if conservation.limit is not None else False
                    )
                else:
                    self.conservation_row.set_subtitle(
                        conservation.error or "Tidak didukung perangkat ini"
                    )
                    self.conservation_switch.set_active(False)
            except Exception as exc:
                self.backend_row.set_subtitle(f"Gagal membaca status: {exc}")
            finally:
                self._updating = False
            return False

        def on_profile_toggled(self, button: Gtk.CheckButton, mode: PowerMode) -> None:
            if self._updating or self._busy or not button.get_active():
                return
            self._busy = True
            self._set_profile_buttons_sensitive(False)

            def worker() -> None:
                result = (self.power or PowerManager()).set_mode(mode)
                if result.success:
                    self.notifier.send(*profile_notification(mode))
                GLib.idle_add(self._finish_action, result.success, result.message)

            threading.Thread(target=worker, daemon=True).start()

        def on_conservation_toggled(self, switch: Gtk.Switch, _param: object) -> None:
            if self._updating or self._busy:
                return
            limit = 60 if switch.get_active() else 100
            self._busy = True
            switch.set_sensitive(False)

            def worker() -> None:
                result = self.conservation.set_limit(limit)
                if result.success:
                    self.notifier.send(*conservation_notification(limit))
                GLib.idle_add(self._finish_action, result.success, result.message)

            threading.Thread(target=worker, daemon=True).start()

        def on_screenshots(self, _button: Gtk.Button) -> None:
            # A separate application ID keeps the offline gallery independent.
            Gio.Subprocess.new(
                [sys.executable, "-m", "plpower", "screenshots"], Gio.SubprocessFlags.NONE
            )

        def on_test_notification(self, _button: Gtk.Button) -> None:
            result = self.notifier.send(
                "PLPower siap",
                "Notifikasi desktop berhasil ditampilkan.",
                "id.plpower.PLPower",
            )
            self.show_toast("Notifikasi dikirim." if result.success else f"Gagal: {result.message}")

        def _set_profile_buttons_sensitive(self, sensitive: bool) -> None:
            for button in self.profile_buttons.values():
                button.set_sensitive(sensitive)

        def _finish_action(self, success: bool, message: str) -> bool:
            self._busy = False
            self.show_toast(message)
            self._set_profile_buttons_sensitive(True)
            self.refresh_ui()
            return False

    class PLPowerApplication(Adw.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id="id.plpower.PLPower",
                flags=Gio.ApplicationFlags(0),
            )
            self.window: PLPowerWindow | None = None

        def do_activate(self) -> None:
            if self.window is None:
                self.window = PLPowerWindow(self)
                self.window.connect("destroy", self._window_destroyed)
            self.window.present()

        def _window_destroyed(self, _window: object) -> None:
            self.window = None

    return PLPowerApplication().run([sys.argv[0]])
