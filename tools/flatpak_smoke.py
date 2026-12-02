"""Exercise an INSTALLED Flatpak, not a host-Python substitute.

Requires a session bus + X11 display (CI: dbus-run-session -- xvfb-run -a).
No power setting is written on the host by this test.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

APP = "id.plpower.PLPower"
ROOT = Path(__file__).resolve().parents[1]


def run(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if result.returncode:
        print(result.stdout)
        print(result.stderr, file=sys.stderr)
        raise SystemExit(result.returncode)
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["x11", "wayland"], default="x11")
    args = parser.parse_args()
    version = run(["flatpak", "run", APP, "--version"])
    assert "0.3.0" in version, version
    data = json.loads(run(["flatpak", "run", APP, "status", "--json"]))
    assert data["application_id"] == APP
    doctor = json.loads(run(["flatpak", "run", APP, "doctor", "--json"]))
    assert doctor["packaging"] == "Flatpak"
    print("Installed Flatpak CLI and JSON: PASS")

    # Reuse the GTK smoke test code, but execute it INSIDE the built runtime.
    sys.path.insert(0, str(ROOT / "tools"))
    from desktop_smoke import GUI

    print(
        run(
            [
                "flatpak",
                "run",
                "--command=python3",
                "--env=PYTHONPATH=/app/lib/plpower",
                "--env=GDK_BACKEND=" + args.backend,
                "--env=PLPOWER_TEST_BACKEND=" + args.backend,
                APP,
                "-c",
                GUI,
            ]
        ),
        end="",
    )

    session = json.loads(run(["flatpak", "run", APP, "session", "--json"]))
    assert session["startup_action"] == "gui", session
    autostart_script = GUI.replace(
        "from plpower.gui import run_gui",
        "from plpower.cli import main\nrun_gui = lambda: main(['autostart'])",
    )
    print(
        run(
            [
                "flatpak",
                "run",
                "--command=python3",
                "--env=PYTHONPATH=/app/lib/plpower",
                "--env=GDK_BACKEND=" + args.backend,
                "--env=PLPOWER_TEST_BACKEND=" + args.backend,
                APP,
                "-c",
                autostart_script,
            ]
        ),
        end="",
    )
    print("No panel/tray: autostart visibly falls back to GTK window: PASS")

    exported = Path.home() / ".local/share/flatpak/exports/share"
    assert (exported / "applications/id.plpower.PLPower.desktop").is_file()
    assert (exported / "icons/hicolor/scalable/apps/id.plpower.PLPower.svg").is_file()
    assert (exported / "icons/hicolor/128x128/apps/id.plpower.PLPower.png").is_file()
    print("Flatpak exported launcher and icons: PASS")

    gallery_script = GUI.replace(
        "from plpower.gui import run_gui", "from plpower.gallery import run_gallery as run_gui"
    ).replace("!= 'PLPower'", "!= 'Screenshot PLPower'")
    print(
        run(
            [
                "flatpak",
                "run",
                "--command=python3",
                "--env=PYTHONPATH=/app/lib/plpower",
                "--env=GDK_BACKEND=" + args.backend,
                "--env=PLPOWER_TEST_BACKEND=" + args.backend,
                APP,
                "-c",
                gallery_script,
            ]
        ),
        end="",
    )
    print("Offline screenshot gallery: PASS")
    # Native integration paths must NOT be writable in the sandbox.
    script = """
import os
assert not os.access('/etc/systemd/system', os.W_OK)
assert not os.access('/sys/class/power_supply', os.W_OK)
from plpower.gallery import screenshot_directory
for theme in ('light', 'dark'):
    path = screenshot_directory() / ('plpower-' + theme + '.png')
    assert path.read_bytes()[:8] == b'\\x89PNG\\r\\n\\x1a\\n'
from plpower.sni import SNI_XML, MENU_XML
from gi.repository import Gio
for xml in (SNI_XML, MENU_XML):
    Gio.DBusNodeInfo.new_for_xml(xml)
print('Sandbox host-write isolation and SNI XML: PASS')
"""
    print(
        run(
            [
                "flatpak",
                "run",
                "--command=python3",
                "--env=PYTHONPATH=/app/lib/plpower",
                APP,
                "-c",
                script,
            ]
        ),
        end="",
    )


if __name__ == "__main__":
    main()
