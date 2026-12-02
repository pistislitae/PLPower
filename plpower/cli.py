"""Antarmuka baris perintah PLPower."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, APP_SUMMARY, __version__
from .core import (
    MODE_LABELS,
    ConservationController,
    PowerManager,
    PowerMode,
    collect_status,
)
from .notify import Notifier, conservation_notification, profile_notification

EXTENSION_UUID = "plpower@plpower.id"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plpower",
        description=f"{APP_NAME} — {APP_SUMMARY}",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    status_parser = subparsers.add_parser("status", help="tampilkan status daya, suhu, dan baterai")
    status_parser.add_argument("--json", action="store_true", help="keluarkan JSON untuk integrasi")

    for command, help_text in (
        ("hemat", "aktifkan profil hemat daya"),
        ("normal", "aktifkan profil seimbang"),
        ("performa", "aktifkan profil performa"),
        ("ngebut", "alias untuk performa"),
        ("cas60", "batasi pengisian baterai hingga sekitar 60%"),
        ("cas100", "izinkan pengisian baterai hingga 100%"),
    ):
        command_parser = subparsers.add_parser(command, help=help_text.replace("%", "%%"))
        command_parser.add_argument(
            "--no-notify",
            action="store_true",
            help="jangan tampilkan notifikasi desktop",
        )

    subparsers.add_parser("screenshots", help="lihat screenshot yang disertakan, tanpa jaringan")
    session_parser = subparsers.add_parser("session", help="diagnosis kemampuan DE/WM/compositor")
    session_parser.add_argument("--json", action="store_true")
    panel_parser = subparsers.add_parser(
        "panel", help="keluaran satu kali untuk Waybar/Polybar/Eww/AGS"
    )
    panel_parser.add_argument("--format", choices=["json", "text"], default="json")
    subparsers.add_parser("gui", help="buka panel kontrol grafis")
    subparsers.add_parser("autostart", help="mulai integrasi sesuai desktop")
    subparsers.add_parser("tray", help="jalankan indikator desktop non-GNOME")
    subparsers.add_parser("notify-test", help="kirim notifikasi untuk menguji sesi desktop")

    doctor_parser = subparsers.add_parser(
        "doctor", help="periksa dependensi, backend, dan integrasi desktop"
    )
    doctor_parser.add_argument(
        "--json", action="store_true", help="keluarkan hasil pemeriksaan sebagai JSON"
    )
    return parser


def _print_status(as_json: bool) -> int:
    status = collect_status()
    if as_json:
        print(json.dumps(status.to_dict(), ensure_ascii=False, indent=2))
        return 0

    battery = status.battery
    conservation = status.conservation
    mode_label = MODE_LABELS[status.mode] if status.mode else "Tidak diketahui"
    capacity = f"{battery.capacity}%" if battery.capacity is not None else "Tidak diketahui"
    cycles = str(battery.cycle_count) if battery.cycle_count is not None else "Tidak tersedia"
    temperature = (
        f"{status.cpu_temp_c:.1f} °C" if status.cpu_temp_c is not None else "Tidak tersedia"
    )

    if not conservation.supported:
        conservation_label = conservation.error or "Tidak didukung"
    elif conservation.limit is not None:
        conservation_label = f"Batas {conservation.limit}%"
    elif conservation.enabled is not None:
        conservation_label = "Aktif" if conservation.enabled else "Nonaktif"
    else:
        conservation_label = "Terdeteksi, nilai tidak terbaca"

    print(f"{APP_NAME} {__version__}")
    print(f"Backend daya : {status.backend or 'Tidak ditemukan'}")
    print(f"Profil       : {mode_label}")
    print(f"Suhu CPU     : {temperature}")
    if battery.present:
        print(f"Baterai      : {capacity} ({battery.status}) | Siklus: {cycles}")
    else:
        print("Baterai      : Tidak terdeteksi")
    print(f"Batas cas    : {conservation_label}")
    return 0


def _set_profile(mode: PowerMode, show_notification: bool) -> int:
    manager = PowerManager()
    result = manager.set_mode(mode)
    if not result.success:
        print(f"Gagal: {result.message}", file=sys.stderr)
        return 1

    if show_notification:
        notification = Notifier().send(*profile_notification(mode))
        if not notification.success:
            print("Peringatan notifikasi: " + notification.message, file=sys.stderr)
    print(result.message)
    return 0


def _set_limit(limit: int, show_notification: bool) -> int:
    controller = ConservationController()
    result = controller.set_limit(limit)
    if not result.success:
        print(f"Gagal: {result.message}", file=sys.stderr)
        return 1

    if show_notification:
        notification = Notifier().send(*conservation_notification(limit))
        if not notification.success:
            print("Peringatan notifikasi: " + notification.message, file=sys.stderr)
    print(result.message)
    return 0


def _gi_check(namespace: str, version: str) -> bool:
    code = (
        "import gi; "
        f"gi.require_version({namespace!r}, {version!r}); "
        f"from gi.repository import {namespace}; "
        "print('ok')"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _gnome_extension_state() -> dict[str, object]:
    extension_dir = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / EXTENSION_UUID
    state: dict[str, object] = {
        "uuid": EXTENSION_UUID,
        "installed": extension_dir.is_dir(),
        "enabled": False,
        "gnome_shell": shutil.which("gnome-shell"),
        "gnome_extensions_cli": shutil.which("gnome-extensions"),
    }
    executable = shutil.which("gnome-extensions")
    if executable:
        try:
            result = subprocess.run(
                [executable, "list", "--enabled"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            state["enabled"] = EXTENSION_UUID in result.stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return state


def _doctor(as_json: bool) -> int:
    if os.environ.get("FLATPAK_ID") == APP_ID:
        from .sandbox import DBusPowerBackend, HostController

        remote = DBusPowerBackend()
        host = HostController()
        host.telemetry()
        from .session import capabilities

        sandbox_checks = {
            "application": APP_NAME,
            "version": __version__,
            "packaging": "Flatpak",
            "session": capabilities().to_dict(),
            "backend": remote.name,
            "backend_error": remote.last_error if not remote.name else None,
            "host_integration": not bool(host.last_error),
            "host_error": host.last_error or None,
            "note": "GNOME extension and host battery service are installed separately on the host.",
        }
        print(json.dumps(sandbox_checks, ensure_ascii=False, indent=2))
        return 0
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    session_type = os.environ.get("XDG_SESSION_TYPE", "")
    is_gnome = "GNOME" in desktop.upper()
    extension = _gnome_extension_state()

    checks: dict[str, object] = {
        "application": APP_NAME,
        "version": __version__,
        "python": sys.version.split()[0],
        "desktop": desktop or "Tidak diketahui",
        "session_type": session_type or "Tidak diketahui",
        "gtk4": _gi_check("Gtk", "4.0"),
        "libadwaita": _gi_check("Adw", "1"),
        "appindicator": _gi_check("AyatanaAppIndicator3", "0.1")
        or _gi_check("AppIndicator3", "0.1"),
        "powerprofilesctl": shutil.which("powerprofilesctl"),
        "tuned_adm": shutil.which("tuned-adm"),
        "notify_send": shutil.which("notify-send"),
        "gnome_extension": extension,
        "battery_helper": Path("/usr/local/libexec/plpower-power-helper").is_file(),
        "polkit_rule": Path("/etc/polkit-1/rules.d/49-plpower.rules").is_file(),
    }

    problems: list[str] = []
    if not checks["gtk4"] or not checks["libadwaita"]:
        problems.append("GTK4/Libadwaita belum lengkap; panel grafis tidak dapat dibuka.")
    if not checks["powerprofilesctl"] and not checks["tuned_adm"]:
        problems.append("Backend daya tidak ditemukan.")
    if is_gnome and not extension["installed"]:
        problems.append("Ekstensi GNOME belum terpasang; ikon bar tidak akan muncul.")
    elif is_gnome and not extension["enabled"]:
        problems.append("Ekstensi GNOME terpasang tetapi belum aktif; logout/login lalu aktifkan.")
    if not is_gnome and not checks["appindicator"]:
        problems.append("AppIndicator tidak tersedia; ikon tray mungkin tidak muncul.")

    checks["problems"] = problems
    if as_json:
        print(json.dumps(checks, ensure_ascii=False, indent=2))
        return 0

    print(f"{APP_NAME} Doctor")
    print(f"Desktop       : {checks['desktop']} ({checks['session_type']})")
    print(f"Python        : {checks['python']}")
    print(f"GTK4          : {'OK' if checks['gtk4'] else 'Tidak tersedia'}")
    print(f"Libadwaita    : {'OK' if checks['libadwaita'] else 'Tidak tersedia'}")
    print(f"AppIndicator  : {'OK' if checks['appindicator'] else 'Tidak tersedia'}")
    print(
        f"Backend daya  : {checks['powerprofilesctl'] or checks['tuned_adm'] or 'Tidak ditemukan'}"
    )
    print(f"Helper baterai: {'OK' if checks['battery_helper'] else 'Belum terpasang'}")
    if is_gnome:
        print(
            "Ekstensi GNOME: "
            f"{'aktif' if extension['enabled'] else 'terpasang, belum aktif' if extension['installed'] else 'belum terpasang'}"
        )
    if problems:
        print("\nPerlu perhatian:")
        for problem in problems:
            print(f"- {problem}")
    else:
        print("\nSemua pemeriksaan utama berhasil.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "gui"

    if command == "session":
        from .session import capabilities, startup_action

        session = capabilities()
        data = session.to_dict()
        data["startup_action"] = startup_action(session)
        data["note"] = (
            "Tray dan notifikasi memerlukan layanan sesi; GUI/CLI tidak memerlukan panel."
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if command == "panel":
        from .session import panel_payload

        payload = panel_payload(collect_status().to_dict())
        print(json.dumps(payload, ensure_ascii=False) if args.format == "json" else payload["text"])
        return 0
    if command == "screenshots":
        from .gallery import run_gallery

        return run_gallery()
    if command == "status":
        return _print_status(args.json)
    if command == "hemat":
        return _set_profile(PowerMode.POWER_SAVER, not args.no_notify)
    if command == "normal":
        return _set_profile(PowerMode.BALANCED, not args.no_notify)
    if command in {"performa", "ngebut"}:
        return _set_profile(PowerMode.PERFORMANCE, not args.no_notify)
    if command == "cas60":
        return _set_limit(60, not args.no_notify)
    if command == "cas100":
        return _set_limit(100, not args.no_notify)
    if command == "notify-test":
        result = Notifier().send(
            "PLPower siap",
            "Notifikasi desktop berhasil ditampilkan.",
            APP_ID,
        )
        if result.success:
            print("Notifikasi dikirim ke sesi desktop.")
            return 0
        print(f"Gagal mengirim notifikasi: {result.message}", file=sys.stderr)
        return 1
    if command == "doctor":
        return _doctor(args.json)
    if command == "gui":
        from .gui import run_gui

        return run_gui()
    if command == "autostart":
        from .session import capabilities, startup_action

        action = startup_action(capabilities())
        if action == "extension":
            return 0
        if action == "tray":
            from .tray import run_tray

            tray_exit = run_tray()
            if tray_exit == 0:
                return 0
            print("Tray gagal; membuka panel GTK sebagai pengganti.", file=sys.stderr)
        elif action == "unavailable":
            print(
                "Sesi grafis/tray tidak tersedia. Gunakan 'plpower status' atau CLI.",
                file=sys.stderr,
            )
            return 2
        from .gui import run_gui

        return run_gui()
    if command == "tray":
        from .tray import run_tray

        return run_tray()

    parser.print_help()
    return 2
