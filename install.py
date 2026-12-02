#!/usr/bin/env python3
"""Installer per pengguna. Jalankan tanpa sudo; --with-system meminta sudo terpisah."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

UUID = "plpower@plpower.id"
SOURCE = Path(__file__).resolve().parent


def distro_family(info: dict[str, str]) -> str:
    ids = (info.get("ID", "") + " " + info.get("ID_LIKE", "")).split()
    for family, variants in (
        ("fedora", {"fedora", "rhel", "centos", "rocky", "almalinux"}),
        ("debian", {"debian", "ubuntu", "linuxmint", "zorin"}),
        ("arch", {"arch", "manjaro", "endeavouros"}),
        ("suse", {"opensuse", "opensuse-tumbleweed", "opensuse-leap", "suse", "sles"}),
    ):
        if set(ids) & variants:
            return family
    return "unknown"


def dependency_command(family: str, backend: str) -> list[str]:
    packages = {
        "fedora": [
            "dnf",
            "install",
            "-y",
            "python3-gobject",
            "gtk4",
            "libadwaita",
            "libayatana-appindicator-gtk3",
            "libnotify",
            "polkit",
        ],
        "debian": [
            "apt-get",
            "install",
            "-y",
            "python3-gi",
            "gir1.2-gtk-4.0",
            "gir1.2-adw-1",
            "gir1.2-ayatanaappindicator3-0.1",
            "libnotify-bin",
            "pkexec",
        ],
        "arch": [
            "pacman",
            "-S",
            "--needed",
            "--noconfirm",
            "python-gobject",
            "gtk4",
            "libadwaita",
            "libayatana-appindicator",
            "libnotify",
            "polkit",
        ],
        "suse": [
            "zypper",
            "--non-interactive",
            "install",
            "python3-gobject",
            "typelib-1_0-Gtk-4_0",
            "typelib-1_0-Adw-1",
            "typelib-1_0-AyatanaAppIndicator3-0_1",
            "libnotify-tools",
            "polkit",
        ],
    }
    command = list(packages.get(family, []))
    if not command:
        raise ValueError(
            "Distro belum dikenal. Pasang dependensi secara manual lalu install tanpa --deps."
        )
    if backend != "keep":
        command.append("tuned" if backend == "tuned" else "power-profiles-daemon")
    return command


def run(args: list[str]) -> None:
    subprocess.run(args, check=True)


def root_run(args: list[str]) -> None:
    run(["sudo", *args])


def desktop_quote(value: str) -> str:
    # Desktop Entry Exec has its own escaping, not shell escaping.
    escaped = (
        value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    )
    return '"' + escaped.replace("%", "%%") + '"'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--deps",
        action="store_true",
        help="pasang dependensi dengan sudo (tidak mengganti service aktif)",
    )
    parser.add_argument(
        "--backend",
        choices=["keep", "ppd", "tuned"],
        default="keep",
        help="backend yang akan dipasang bersama --deps; default keep, tidak mengubah backend sistem",
    )
    parser.add_argument(
        "--with-system",
        action="store_true",
        help="pasang helper dan kebijakan Polkit (meminta autentikasi admin)",
    )
    parser.add_argument(
        "--remove-system",
        action="store_true",
        help="hapus helper bersama dan kebijakan Polkit dengan sudo",
    )
    parser.add_argument("--uninstall", action="store_true", help="hapus instalasi pengguna ini")
    parser.add_argument(
        "--no-enable-extension",
        action="store_true",
        help="jangan mencoba mengaktifkan ekstensi GNOME sekarang",
    )
    parser.add_argument(
        "--plan", action="store_true", help="tampilkan rencana dependensi saja, tanpa perubahan"
    )
    args = parser.parse_args(argv)
    try:
        info = __import__("platform").freedesktop_os_release()
    except OSError:
        info = {}
    family = distro_family(info)
    if args.plan:
        print(
            json.dumps(
                {
                    "family": family,
                    "backend": args.backend,
                    "command": dependency_command(family, args.backend),
                },
                indent=2,
            )
        )
        return 0
    if os.geteuid() == 0:
        parser.error("Jalankan sebagai pengguna desktop biasa, bukan sudo/root.")
    home = Path.home()
    app = home / ".local/share/plpower"
    extension = home / ".local/share/gnome-shell/extensions" / UUID
    launcher = home / ".local/bin/plpower"
    alias = home / ".local/bin/PLPower"
    desktop = home / ".local/share/applications/id.plpower.PLPower.desktop"
    autostart = home / ".config/autostart/plpower.desktop"
    icon = home / ".local/share/icons/hicolor/scalable/apps/id.plpower.PLPower.svg"
    if args.remove_system:
        print("Menghapus helper bersama; pengguna PLPower lain mungkin masih memerlukannya.")
        root_run(
            [
                "rm",
                "-f",
                "/etc/polkit-1/rules.d/49-plpower.rules",
                "/usr/local/libexec/plpower-power-helper",
            ]
        )
    if args.remove_system and not args.uninstall:
        return 0
    if args.uninstall:
        if shutil.which("gnome-extensions"):
            subprocess.run(["gnome-extensions", "disable", UUID], check=False)
        print(
            "Menghapus file instalasi PLPower milik pengguna ini; proses tray akan berhenti pada logout."
        )
        for path in (launcher, alias, desktop, autostart, icon):
            path.unlink(missing_ok=True)
        for path in (app, extension):
            if path.exists():
                shutil.rmtree(path)
        print("Uninstall selesai. Helper sistem hanya dihapus dengan --remove-system.")
        return 0
    if args.deps:
        if Path("/run/ostree-booted").exists():
            raise ValueError(
                "Sistem immutable/ostree: pasang dependensi di host sesuai distro lalu reboot. Installer --deps tidak dijalankan."
            )
        if family == "debian":
            root_run(["apt-get", "update"])
        root_run(dependency_command(family, args.backend))
    if alias.exists() and not alias.is_symlink():
        raise ValueError(f"{alias} sudah ada dan bukan symlink; tidak ditimpa.")
    for path in (launcher, desktop, autostart, icon):
        path.parent.mkdir(parents=True, exist_ok=True)
    app.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        SOURCE / "plpower",
        app / "plpower",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    if (SOURCE / "data/screenshots").is_dir():
        shutil.copytree(SOURCE / "data/screenshots", app / "data/screenshots", dirs_exist_ok=True)
    shutil.copy2(SOURCE / "install.py", app / "uninstall.py")
    # System Python has distro-installed GI; avoid virtualenv/conda Python.
    launcher.write_text(
        "#!/bin/sh\nexport PYTHONPATH="
        + shlex.quote(str(app))
        + "\nexport PLPOWER_LAUNCHER="
        + shlex.quote(str(launcher))
        + '\nexec /usr/bin/python3 -m plpower "$@"\n'
    )
    launcher.chmod(0o755)
    if alias.exists() and not alias.is_symlink():
        raise ValueError(f"{alias} sudah ada dan bukan symlink; tidak ditimpa.")
    alias.unlink(missing_ok=True)
    alias.symlink_to("plpower")
    template = (SOURCE / "data/id.plpower.PLPower.desktop.in").read_text()
    desktop.write_text(template.replace("__LAUNCHER__", desktop_quote(str(launcher))))
    autostart.write_text(
        "[Desktop Entry]\nType=Application\nName=PLPower Indicator\n"
        "Exec=" + desktop_quote(str(launcher)) + " autostart\n"
        "Icon=id.plpower.PLPower\nTerminal=false\nX-GNOME-Autostart-enabled=true\n"
    )
    shutil.copy2(SOURCE / "data/id.plpower.PLPower.svg", icon)
    shutil.copytree(SOURCE / "gnome-extension" / UUID, extension, dirs_exist_ok=True)
    if args.with_system:
        root_run(["install", "-d", "-m", "755", "/usr/local/libexec", "/etc/polkit-1/rules.d"])
        root_run(
            [
                "install",
                "-o",
                "root",
                "-g",
                "root",
                "-m",
                "755",
                str(SOURCE / "data/plpower-power-helper"),
                "/usr/local/libexec/plpower-power-helper",
            ]
        )
        root_run(
            [
                "install",
                "-o",
                "root",
                "-g",
                "root",
                "-m",
                "644",
                str(SOURCE / "data/49-plpower.rules"),
                "/etc/polkit-1/rules.d/49-plpower.rules",
            ]
        )
    if not args.no_enable_extension and shutil.which("gnome-extensions"):
        result = subprocess.run(["gnome-extensions", "enable", UUID], check=False)
        if result.returncode:
            print(
                "Ekstensi belum dapat diaktifkan: logout/login lalu jalankan gnome-extensions enable "
                + UUID
            )
    for executable, target in [
        ("update-desktop-database", desktop.parent),
        ("gtk-update-icon-cache", home / ".local/share/icons/hicolor"),
    ]:
        if shutil.which(executable):
            subprocess.run([executable, str(target)], check=False, capture_output=True)
    print(f"PLPower terpasang: {launcher}")
    print("GNOME 45–51: logout/login, lalu gnome-extensions enable " + UUID)
    print("CLI: ~/.local/bin/plpower doctor; status; hemat; normal; performa; cas60; cas100")
    print(
        "Batas cas memerlukan dukungan kernel/firmware. Conservation mode Lenovo biasanya sekitar 55–60%, bukan nilai pasti."
    )
    print(
        "Backend tidak diaktifkan/diganti otomatis. Periksa service sesuai distro bila profil belum terbaca."
    )
    print("Uninstall: /usr/bin/python3 ~/.local/share/plpower/uninstall.py --uninstall")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Installer gagal: {exc}", file=sys.stderr)
        raise SystemExit(1)
