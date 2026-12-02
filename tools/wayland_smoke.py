"""Real headless Weston compositor + installed Flatpak Wayland test.

Run under dbus-run-session. Uses no Xwayland, desktop panel, or GNOME Shell.
All owned processes are terminated and reaped, including on test failure.
"""

from __future__ import annotations

import os
import selectors
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def wait_wayland(path: Path, child: subprocess.Popen, timeout: float = 12) -> None:
    # Check the actual Unix display socket, not a guessed startup delay.
    deadline = time.monotonic() + timeout
    selector = selectors.DefaultSelector()
    try:
        if child.stdout:
            selector.register(child.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("Weston exited before the Wayland display was ready")
            if path.exists():
                with socket.socket(socket.AF_UNIX) as probe:
                    try:
                        probe.connect(str(path))
                        return
                    except OSError:
                        pass
            # Weston startup logs wake this bounded wait; no external CLI polling.
            events = selector.select(timeout=0.2)
            for key, _ in events:
                os.read(key.fileobj.fileno(), 4096)
        raise TimeoutError("Weston did not create a usable Wayland socket")
    finally:
        selector.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="plpower-wayland-") as tmp:
        runtime = Path(tmp)
        runtime.chmod(0o700)
        env = dict(
            os.environ,
            XDG_RUNTIME_DIR=str(runtime),
            WAYLAND_DISPLAY="plpower-wayland",
            XDG_SESSION_TYPE="wayland",
            GDK_BACKEND="wayland",
            GTK_A11Y="none",
            NO_AT_BRIDGE="1",
        )
        env.pop("DISPLAY", None)
        command = [
            "weston",
            "--backend=headless",
            "--renderer=pixman",
            "--no-config",
            "--socket=plpower-wayland",
            "--idle-time=0",
            "--width=1280",
            "--height=1080",
        ]
        weston = subprocess.Popen(
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        try:
            wait_wayland(runtime / "plpower-wayland", weston)
            subprocess.run(
                [sys.executable, str(ROOT / "tools/flatpak_smoke.py"), "--backend", "wayland"],
                cwd=ROOT,
                env=env,
                timeout=55,
                check=True,
            )
            print(
                "Installed Flatpak on standalone Weston/Wayland without DISPLAY or Xwayland: PASS"
            )
        finally:
            weston.terminate()
            try:
                weston.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                weston.kill()
                weston.communicate(timeout=5)


if __name__ == "__main__":
    main()
