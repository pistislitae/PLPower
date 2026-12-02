"""Validasi portabel tanpa mengubah instalasi pengguna atau sistem."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(args, **kwargs):
    subprocess.run(args, check=True, cwd=ROOT, **kwargs)


def main():
    run([sys.executable, "-m", "compileall", "-q", "plpower", "install.py", "tests", "tools"])
    run(["sh", "-n", "data/plpower-power-helper"])
    run(
        ["node", "--input-type=module", "--check"],
        input=(ROOT / "gnome-extension/plpower@plpower.id/extension.js").read_text(),
        text=True,
    )
    run(["node", "--check"], input=(ROOT / "data/49-plpower.rules").read_text(), text=True)
    json.loads((ROOT / "gnome-extension/plpower@plpower.id/metadata.json").read_text())
    with tempfile.TemporaryDirectory(prefix="plpower validation ") as home:
        env = dict(os.environ, HOME=home)
        run([sys.executable, "install.py", "--no-enable-extension"], env=env, capture_output=True)
        for relative in (
            ".local/share/applications/id.plpower.PLPower.desktop",
            ".config/autostart/plpower.desktop",
        ):
            run(["desktop-file-validate", str(Path(home) / relative)])
        run(
            [str(Path(home) / ".local/bin/plpower"), "status", "--json"],
            env=env,
            capture_output=True,
        )
        run([sys.executable, "install.py", "--uninstall"], env=env, capture_output=True)
        assert not (Path(home) / ".local/bin/plpower").exists()
    print(
        "Python syntax, shell helper, GNOME JS/JSON, Polkit JS, desktop entries, installer/uninstaller: PASS"
    )


if __name__ == "__main__":
    main()
