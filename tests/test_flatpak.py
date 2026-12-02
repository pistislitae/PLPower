import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from plpower.core import PowerMode
from plpower.host_service import authorized, set_limit_for_sender
from plpower.sandbox import (
    HOST_NAME,
    PPD_ENDPOINTS,
    PROPERTIES,
    BusError,
    DBusPowerBackend,
    HostController,
    upower_battery,
)

ROOT = Path(__file__).resolve().parents[1]


class FakeBus:
    def __init__(self, ppd=True, tuned=False):
        self.ppd = ppd
        self.tuned = tuned
        self.profile = "balanced"
        self.calls = []
        self.denied = False
        self.ignore_write = False
        self.profiles = ["balanced", "power-saver", "performance"]

    def __call__(self, name, path, interface, method, signature, values):
        self.calls.append((name, path, interface, method, signature, values))
        if name in [e[0] for e in PPD_ENDPOINTS] and self.ppd:
            if method == "Get":
                if values[1] == "Profiles":
                    return ([{"Profile": item} for item in self.profiles],)
                return (self.profile,)
            if method == "Set":
                if self.denied:
                    raise BusError("NotAuthorized")
                if not self.ignore_write:
                    self.profile = values[2]
                return ()
        if name == "com.redhat.tuned" and self.tuned:
            if method == "active_profile":
                return (self.profile,)
            if method == "switch_profile":
                if self.denied:
                    return ((False, "Unauthorized"),)
                self.profile = values[0]
                return ((True, "OK"),)
        raise BusError("ServiceUnknown")


class SandboxBackendTests(unittest.TestCase):
    def test_ppd(self):
        bus = FakeBus()
        backend = DBusPowerBackend(bus)
        self.assertEqual(backend.get_mode(), PowerMode.BALANCED)
        self.assertTrue(backend.set_mode(PowerMode.POWER_SAVER).success)
        self.assertEqual(bus.calls[-2][2:5], (PROPERTIES, "Set", "(ssv)"))

    def test_legacy_ppd_endpoint(self):
        bus = FakeBus()

        def call(*args):
            if args[0] == PPD_ENDPOINTS[0][0]:
                raise BusError("ServiceUnknown")
            return bus(*args)

        self.assertEqual(DBusPowerBackend(call).endpoint, PPD_ENDPOINTS[1])

    def test_missing(self):
        backend = DBusPowerBackend(FakeBus(False))
        self.assertIsNone(backend.name)
        self.assertFalse(backend.set_mode(PowerMode.BALANCED).success)

    def test_tuned(self):
        bus = FakeBus(False, True)
        backend = DBusPowerBackend(bus)
        self.assertEqual(backend.name, "tuned D-Bus")
        self.assertTrue(backend.set_mode(PowerMode.PERFORMANCE).success)
        self.assertEqual(bus.profile, "throughput-performance")

    def test_denied(self):
        for bus in (FakeBus(), FakeBus(False, True)):
            bus.denied = True
            self.assertFalse(DBusPowerBackend(bus).set_mode(PowerMode.POWER_SAVER).success)

    def test_unsupported_profile(self):
        bus = FakeBus()
        bus.profiles.remove("performance")
        self.assertFalse(DBusPowerBackend(bus).set_mode(PowerMode.PERFORMANCE).success)
        self.assertNotIn("Set", [c[3] for c in bus.calls])

    def test_verify_write(self):
        bus = FakeBus()
        bus.ignore_write = True
        self.assertFalse(DBusPowerBackend(bus).set_mode(PowerMode.POWER_SAVER).success)

    def test_invalid_profile(self):
        self.assertFalse(DBusPowerBackend(FakeBus()).set_mode("arbitrary").success)

    def test_upower(self):
        def call(name, path, interface, method, signature, values):
            if method == "EnumerateDevices":
                return (["/mouse", "/battery"],)
            return (
                {
                    "Type": 2,
                    "IsPresent": True,
                    "PowerSupply": path == "/battery",
                    "NativePath": "BAT0",
                    "Percentage": 81.4,
                    "State": 2,
                    "ChargeCycles": 120,
                },
            )

        battery = upower_battery(call)
        self.assertEqual(
            (battery.capacity, battery.cycle_count, battery.status), (81, 120, "Discharging")
        )

    def test_upower_absent(self):
        self.assertFalse(upower_battery(FakeBus(False)).present)

    def test_host_unavailable(self):
        host = HostController(FakeBus(False))
        self.assertFalse(host.status().supported)
        self.assertFalse(host.set_limit(60).success)

    def test_no_arbitrary_host_inputs(self):
        bus = FakeBus(False)
        host = HostController(bus)
        for value in (0, 42, "60", True, "/sys/foo", 1000):
            self.assertFalse(host.set_limit(value).success)
        self.assertFalse(bus.calls)

    def test_host_fixed_call(self):
        calls = []

        def call(*args):
            calls.append(args)
            return (True, "OK")

        self.assertTrue(HostController(call).set_limit(60).success)
        self.assertEqual(
            calls[0], (HOST_NAME, "/id/plpower/Host", HOST_NAME, "SetLimit", "(u)", (60,))
        )

    def test_pkcheck_identity_from_sender(self):
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(authorized(":1.42"))
            self.assertIn("--system-bus-name", run.call_args.args[0])
            self.assertIn(":1.42", run.call_args.args[0])
            self.assertFalse(authorized("root"))

    def test_pkcheck_fails_closed(self):
        with patch("subprocess.run", side_effect=OSError("missing")):
            self.assertFalse(authorized(":1.4"))

    def test_host_denied_never_writes(self):
        with (
            patch("plpower.host_service.authorized", return_value=False),
            patch("plpower.host_service.ConservationController") as controller,
        ):
            self.assertFalse(set_limit_for_sender(":1.3", 60).success)
            controller.assert_not_called()

    def test_host_bad_limit_never_authenticates(self):
        with patch("plpower.host_service.authorized") as auth:
            for value in (42, True, "60", 0):
                self.assertFalse(set_limit_for_sender(":1.3", value).success)
            auth.assert_not_called()

    def test_host_authorized_fixed_limit(self):
        with (
            patch("plpower.host_service.authorized", return_value=True) as auth,
            patch("plpower.host_service.ConservationController") as controller,
        ):
            controller.return_value.set_limit.return_value = __import__(
                "plpower.core", fromlist=["OperationResult"]
            ).OperationResult(True, "OK")
            self.assertTrue(set_limit_for_sender(":1.8", 60).success)
            auth.assert_called_once_with(":1.8")
            controller.return_value.set_limit.assert_called_once_with(60)

    def test_manifest_least_privilege(self):
        manifest = json.loads((ROOT / "flatpak/id.plpower.PLPower.json").read_text())
        permissions = manifest["finish-args"]
        self.assertEqual(manifest["app-id"], "id.plpower.PLPower")
        for unsafe in (
            "--filesystem=host",
            "--filesystem=home",
            "--device=all",
            "--socket=system-bus",
            "--socket=session-bus",
            "--talk-name=org.freedesktop.Flatpak",
            "--share=network",
        ):
            self.assertNotIn(unsafe, permissions)
        self.assertIn("--system-talk-name=id.plpower.Host", permissions)

    def test_icons_complete(self):
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            data = (ROOT / f"data/icons/{size}x{size}/id.plpower.PLPower.png").read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(data[16:20], "big"), size)
            self.assertEqual(int.from_bytes(data[20:24], "big"), size)

    @unittest.skipUnless(importlib.util.find_spec("gi"), "GI runtime not installed")
    def test_sni_introspection(self):
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        from plpower.sni import MENU_XML, SNI_XML

        for xml in (SNI_XML, MENU_XML):
            self.assertEqual(len(Gio.DBusNodeInfo.new_for_xml(xml).interfaces), 1)


if __name__ == "__main__":
    unittest.main()
