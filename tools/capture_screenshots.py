"""Capture real X11 application windows; no generated imagery or demo data.

Run inside xvfb-run + dbus-run-session. --flatpak captures the installed Flatpak.
Requires scrot on the host only; it is NOT an application dependency/permission.
"""

from __future__ import annotations

import argparse
import os
import select
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r"""
import signal
import sys
import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GdkX11', '4.0')
from gi.repository import Adw, Gio, GLib, GdkX11
from plpower.gui import run_gui
Adw.init()
Adw.StyleManager.get_default().set_color_scheme(
    Adw.ColorScheme.FORCE_DARK if sys.argv[1] == 'dark' else Adw.ColorScheme.FORCE_LIGHT)
errors = []
sys.excepthook = lambda *args: errors.append(str(args))
def finish():
    app = Gio.Application.get_default()
    if app:
        for window in app.get_windows():
            window.close()
        app.quit()
    return False
def ready():
    app = Gio.Application.get_default()
    window = app.get_windows()[0]
    if window._refreshing:
        return True
    surface = window.get_surface()
    assert isinstance(surface, GdkX11.X11Surface)
    print('XID=' + str(surface.get_xid()), flush=True)
    GLib.timeout_add_seconds(3, finish)
    return False
def resize():
    Gio.Application.get_default().get_windows()[0].set_default_size(640, 840)
    GLib.timeout_add_seconds(2, ready)
    return False
GLib.timeout_add_seconds(1, resize)
GLib.timeout_add_seconds(18, finish)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, finish)
code = run_gui()
assert not errors, errors
raise SystemExit(code)
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flatpak", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "data/screenshots")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        if args.flatpak:
            command = [
                "flatpak",
                "run",
                "--command=python3",
                "--env=PYTHONPATH=/app/lib/plpower",
                "--env=GDK_BACKEND=x11",
                "id.plpower.PLPower",
                "-c",
                SCRIPT,
                theme,
            ]
        else:
            command = ["/usr/bin/python3", "-c", SCRIPT, theme]
        env = dict(
            os.environ, PYTHONPATH=str(ROOT), GDK_BACKEND="x11", GTK_A11Y="none", NO_AT_BRIDGE="1"
        )
        child = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        try:
            readable, _, _ = select.select([child.stdout], [], [], 15)
            assert readable, "Timed out waiting for the rendered application window"
            line = child.stdout.readline().strip()
            assert line.startswith("XID="), line
            window_id = int(line.split("=", 1)[1])
            output = args.output / f"plpower-{theme}.png"
            subprocess.run(
                ["scrot", "--overwrite", "--window", str(window_id), str(output)],
                check=True,
                timeout=10,
            )
            stdout, stderr = child.communicate(timeout=10)
            assert child.returncode == 0, stdout + stderr
            assert output.is_file()
            print(f"Actual {'Flatpak' if args.flatpak else 'native'} {theme} screenshot: {output}")
        finally:
            if child.poll() is None:
                child.terminate()
                child.communicate(timeout=5)


if __name__ == "__main__":
    main()
