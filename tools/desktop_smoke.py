"""Jalankan dengan dbus-run-session -- xvfb-run -a /usr/bin/python3 tools/desktop_smoke.py."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

GUI = """
import os
import sys
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gdk
from plpower.gui import run_gui
errors = []
sys.excepthook = lambda *args: errors.append(args)
def inspect():
    app = Gio.Application.get_default()
    windows = app.get_windows() if app else []
    if not windows or windows[0].get_title() != 'PLPower':
        errors.append('window not created')
    expected = os.environ.get('PLPOWER_TEST_BACKEND')
    display_type = Gdk.Display.get_default().__gtype__.name.lower()
    if expected and expected not in display_type:
        errors.append('Wrong display backend: ' + display_type)
    print('GDK display: ' + display_type)
    for window in windows:
        window.close()
    if app:
        app.quit()
    return False
GLib.timeout_add_seconds(2, inspect)
code = run_gui()
assert not errors, errors
assert code == 0, code
print('GTK4 window created and closed: PASS')
"""
TRAY = """
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib
from plpower.tray import run_tray
GLib.timeout_add_seconds(2, lambda: (Gtk.main_quit(), False)[1])
assert run_tray() == 0
print('AppIndicator created and main loop exited: PASS')
"""
NOTIFY = (
    """
import threading
import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib
from plpower.notify import Notifier
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
    'org.freedesktop.DBus', 'RequestName',
    GLib.Variant('(su)', ('org.freedesktop.Notifications', 0)), None,
    Gio.DBusCallFlags.NONE, 1000, None)
xml = """
    + repr(
        """<node><interface name="org.freedesktop.Notifications"><method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method></interface></node>"""
    )
    + """
seen = []
def method(connection, sender, path, interface, name, parameters, invocation):
    seen.append(parameters.unpack())
    invocation.return_value(GLib.Variant('(u)', (1,)))
node = Gio.DBusNodeInfo.new_for_xml(xml)
reg = bus.register_object('/org/freedesktop/Notifications', node.interfaces[0], method, None, None)
loop = GLib.MainLoop()
results = []
def send():
    results.append(Notifier().send('Test PLPower', 'Test notifikasi'))
    GLib.idle_add(loop.quit)
thread = threading.Thread(target=send)
thread.start()
loop.run()
thread.join(timeout=5)
bus.unregister_object(reg)
assert results[0].success, results
assert seen[0][3] == 'Test PLPower', seen
print('freedesktop D-Bus notification payload: PASS')
"""
)

if __name__ == "__main__":
    for script in (GUI, TRAY, NOTIFY):
        result = subprocess.run(
            [sys.executable, "-c", script], timeout=20, capture_output=True, text=True
        )
        print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, file=sys.stderr, end="")
        if result.returncode:
            raise SystemExit(result.returncode)
