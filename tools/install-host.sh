#!/bin/sh
# Run from the reviewed source archive: sudo sh tools/install-host.sh
set -eu
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo on the host.' >&2; exit 1; }
[ ! -f /.flatpak-info ] || { echo 'Cannot install host integration from a sandbox.' >&2; exit 1; }
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
if [ "${1:-}" = '--uninstall' ]; then
    echo 'Removing only the PLPower host service, policy and root-owned application files.'
    systemctl disable --now plpower-host.service || true
    rm -f /etc/systemd/system/plpower-host.service /etc/dbus-1/system.d/id.plpower.Host.conf /usr/share/polkit-1/actions/id.plpower.Host.policy
    rm -rf /usr/local/lib/plpower-host
    systemctl daemon-reload
    exit 0
fi
[ "$#" -eq 0 ] || { echo 'Unknown argument.' >&2; exit 2; }
command -v systemctl >/dev/null
command -v pkcheck >/dev/null
/usr/bin/python3 -c 'import sys; assert sys.version_info >= (3, 10), "Host integration requires Python 3.10+"; from gi.repository import Gio, GLib'
install -d -o root -g root -m 755 /usr/local/lib/plpower-host/plpower
for file in "$ROOT"/plpower/*.py; do
    install -o root -g root -m 644 "$file" /usr/local/lib/plpower-host/plpower/
done
install -o root -g root -m 644 "$ROOT/host/run.py" /usr/local/lib/plpower-host/run.py
install -D -o root -g root -m 644 "$ROOT/host/id.plpower.Host.conf" /etc/dbus-1/system.d/id.plpower.Host.conf
install -D -o root -g root -m 644 "$ROOT/host/id.plpower.Host.policy" /usr/share/polkit-1/actions/id.plpower.Host.policy
install -D -o root -g root -m 644 "$ROOT/host/plpower-host.service" /etc/systemd/system/plpower-host.service
systemctl daemon-reload
systemctl enable --now plpower-host.service
echo 'Host integration installed. Battery limit still requires kernel/firmware support.'
