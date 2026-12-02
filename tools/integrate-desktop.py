#!/usr/bin/env python3
"""Install/uninstall optional Flatpak tray autostart and GNOME host extension."""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
from pathlib import Path

UUID = "plpower@plpower.id"
ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument(
        "--gnome-extension",
        action="store_true",
        help="install the optional GNOME Shell extension explicitly",
    )
    args = parser.parse_args()
    if os.geteuid() == 0 or Path("/.flatpak-info").exists():
        parser.error("Run as your desktop user on the host, not sudo or Flatpak.")
    extension = Path.home() / ".local/share/gnome-shell/extensions" / UUID
    launcher = Path.home() / ".local/bin/plpower-flatpak"
    autostart = Path.home() / ".config/autostart/plpower-flatpak.desktop"
    if args.uninstall:
        print("Removing PLPower Flatpak desktop integration, including its GNOME extension.")
        if shutil.which("gnome-extensions"):
            subprocess.run(["gnome-extensions", "disable", UUID], check=False)
        if extension.exists():
            shutil.rmtree(extension)
        launcher.unlink(missing_ok=True)
        autostart.unlink(missing_ok=True)
        return
    flatpak = shutil.which("flatpak")
    if not flatpak:
        parser.error("Install Flatpak first.")
    subprocess.run([flatpak, "info", "id.plpower.PLPower"], check=True, capture_output=True)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        "#!/bin/sh\nexec " + shlex.quote(flatpak) + ' run id.plpower.PLPower "$@"\n'
    )
    launcher.chmod(0o755)
    autostart.parent.mkdir(parents=True, exist_ok=True)
    # Flatpak's exported launcher remains the primary application-menu entry.
    autostart.write_text(
        "[Desktop Entry]\nType=Application\nName=PLPower Flatpak Indicator\n"
        f"Exec={flatpak} run id.plpower.PLPower autostart\n"
        "Icon=id.plpower.PLPower\nTerminal=false\nX-GNOME-Autostart-enabled=true\n"
    )
    if args.gnome_extension or "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        shutil.copytree(ROOT / "gnome-extension" / UUID, extension, dirs_exist_ok=True)
        if shutil.which("gnome-extensions"):
            subprocess.run(["gnome-extensions", "enable", UUID], check=False)
        print("GNOME: logout/login, then: gnome-extensions enable " + UUID)
    print("XDG autostart installed. A bare WM/compositor may not read XDG autostart files.")
    print("In that case bind/start: flatpak run id.plpower.PLPower autostart")
    print("The app uses an active GNOME extension or SNI host; otherwise opens its GTK window.")
    print("Examples for panels and compositor shortcuts: " + str(ROOT / "integrations"))


if __name__ == "__main__":
    main()
