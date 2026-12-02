import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from plpower.cli import build_parser, main
from plpower.core import (
    ConservationController,
    PowerManager,
    PowerMode,
    PowerProfilesCtlBackend,
    TunedBackend,
    collect_status,
    read_battery,
    read_conservation,
    read_cpu_temperature,
    run_command,
)
from plpower.notify import Notifier

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def completed(args, code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args, code, stdout, stderr)


class BackendTests(unittest.TestCase):
    def test_missing(self):
        self.assertIsNone(PowerManager(which=lambda _: None).backend)
        self.assertFalse(PowerManager(which=lambda _: None).set_mode(PowerMode.BALANCED).success)

    def test_binary_is_not_active_service(self):
        manager = PowerManager(which=lambda x: "/usr/bin/" + x, runner=lambda a, t: completed(a, 1))
        self.assertIsNone(manager.backend)

    def test_ppd_preferred(self):
        manager = PowerManager(
            which=lambda x: "/usr/bin/" + x, runner=lambda a, t: completed(a, stdout="balanced\n")
        )
        self.assertEqual(manager.backend_name, "power-profiles-daemon")

    def test_tuned_fallback(self):
        def runner(a, t):
            return (
                completed(a, 1)
                if "powerprofilesctl" in a[0]
                else completed(a, stdout="Current active profile: balanced")
            )

        self.assertEqual(PowerManager(which=lambda x: x, runner=runner).backend_name, "tuned")

    def test_tuned_preferred(self):
        manager = PowerManager(
            which=lambda x: x, prefer="tuned", runner=lambda a, t: completed(a, stdout="balanced")
        )
        self.assertEqual(manager.backend_name, "tuned")

    def test_profiles_verified(self):
        for mode, profile in [
            (PowerMode.POWER_SAVER, "power-saver"),
            (PowerMode.BALANCED, "balanced"),
            (PowerMode.PERFORMANCE, "performance"),
        ]:
            calls = []

            def runner(a, t):
                calls.append(a)
                return completed(a, stdout=profile)

            backend = PowerProfilesCtlBackend("/bin/powerprofilesctl", runner)
            self.assertTrue(backend.set_mode(mode).success)
            self.assertEqual(calls[0], ["/bin/powerprofilesctl", "set", profile])

    def test_success_exit_not_enough(self):
        backend = PowerProfilesCtlBackend("ppd", lambda a, t: completed(a, stdout="balanced"))
        self.assertFalse(backend.set_mode(PowerMode.PERFORMANCE).success)

    def test_permission_error(self):
        backend = PowerProfilesCtlBackend(
            "ppd", lambda a, t: completed(a, 1, stderr="Not authorized")
        )
        self.assertIn("Not authorized", backend.set_mode(PowerMode.BALANCED).message)

    def test_tuned_profiles(self):
        for text, mode in [
            ("powersave", PowerMode.POWER_SAVER),
            ("throughput-performance", PowerMode.PERFORMANCE),
            ("balanced", PowerMode.BALANCED),
            ("custom-profile", None),
        ]:
            backend = TunedBackend(
                "tuned-adm", lambda a, t: completed(a, stdout=f"Current active profile: {text}")
            )
            self.assertEqual(backend.get_mode(), mode)

    def test_oserror(self):
        self.assertNotEqual(run_command(["/not/a/plpower/executable"]).returncode, 0)

    def test_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("fake", 1)):
            self.assertNotEqual(run_command(["fake"]).returncode, 0)


class SysfsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(value))
        return path

    def test_absent(self):
        self.assertFalse(read_battery(self.root).present)
        self.assertFalse(read_conservation(self.root).supported)
        self.assertIsNone(read_cpu_temperature(self.root))

    def test_battery(self):
        for name, value in [
            ("type", "Battery"),
            ("capacity", 82),
            ("status", "Charging"),
            ("cycle_count", 123),
        ]:
            self.put("class/power_supply/BAT0/" + name, value)
        data = read_battery(self.root)
        self.assertEqual((data.capacity, data.cycle_count, data.status), (82, 123, "Charging"))

    def test_missing_battery(self):
        self.put("class/power_supply/BAT0/present", 0)
        self.assertFalse(read_battery(self.root).present)

    def test_malformed_capacity(self):
        self.put("class/power_supply/BAT1/capacity", "not an integer")
        self.assertIsNone(read_battery(self.root).capacity)

    def test_capacity_clamped(self):
        self.put("class/power_supply/BAT1/capacity", 110)
        self.assertEqual(read_battery(self.root).capacity, 100)

    def test_cpu_not_nvme(self):
        self.put("class/hwmon/hwmon0/name", "nvme")
        self.put("class/hwmon/hwmon0/temp1_input", 38000)
        self.put("class/hwmon/hwmon1/name", "coretemp")
        self.put("class/hwmon/hwmon1/temp1_input", 56500)
        self.assertEqual(read_cpu_temperature(self.root), 56.5)

    def test_invalid_temperature(self):
        self.put("class/hwmon/hwmon0/name", "k10temp")
        self.put("class/hwmon/hwmon0/temp1_input", 999999)
        self.assertIsNone(read_cpu_temperature(self.root))

    def test_conservation(self):
        path = self.put("bus/platform/drivers/ideapad_acpi/VPC2004:00/conservation_mode", 1)
        controller = ConservationController(self.root)
        self.assertEqual(controller.status().limit, 60)
        self.assertTrue(controller.set_limit(100).success)
        self.assertEqual(path.read_text().strip(), "0")

    def test_threshold(self):
        path = self.put("class/power_supply/BAT0/charge_control_end_threshold", 80)
        self.assertEqual(read_conservation(self.root).limit, 80)
        self.assertTrue(ConservationController(self.root).set_limit(60).success)
        self.assertEqual(path.read_text().strip(), "60")

    def test_bad_threshold(self):
        self.put("class/power_supply/BAT0/charge_control_end_threshold", 200)
        self.assertIsNone(read_conservation(self.root).limit)

    def test_reject_arbitrary_limit(self):
        self.assertFalse(ConservationController(self.root).set_limit(42).success)
        self.assertFalse(ConservationController(self.root).set_limit(60).success)

    def test_fixed_helper_args(self):
        self.put("class/power_supply/BAT0/charge_control_end_threshold", 100)
        helper = self.put("helper", "#!/bin/sh")
        calls = []

        def runner(a, t):
            calls.append(a)
            return completed(a, 1, stderr="denied")

        with patch("os.geteuid", return_value=1000), patch("os.access", return_value=False):
            result = ConservationController(
                self.root, helper, runner, lambda _: "/usr/bin/pkexec"
            ).set_limit(60)
        self.assertFalse(result.success)
        self.assertEqual(calls[0], ["/usr/bin/pkexec", str(helper), "threshold-60"])

    def test_serializable(self):
        status = collect_status(self.root, PowerManager(which=lambda _: None))
        self.assertIsNone(json.loads(json.dumps(status.to_dict()))["mode"])


class CliTests(unittest.TestCase):
    def test_commands(self):
        for command in (
            "hemat",
            "normal",
            "performa",
            "ngebut",
            "cas60",
            "cas100",
            "gui",
            "tray",
            "doctor",
            "autostart",
        ):
            self.assertEqual(build_parser().parse_args([command]).command, command)

    def test_invalid_commands(self):
        for args in (["; rm -rf /"], ["cas60", "arbitrary-path"], ["status", "--bad"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                build_parser().parse_args(args)
            self.assertEqual(exc.exception.code, 2)

    def test_json_no_gtk(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["status", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["application"], "PLPower")

    def test_autostart_active_gnome_extension(self):
        from plpower.session import GNOME_INDICATOR, capabilities

        session = capabilities(env={}, names={GNOME_INDICATOR})
        with patch("plpower.session.capabilities", return_value=session):
            self.assertEqual(main(["autostart"]), 0)

    def test_notification_failure(self):
        with (
            patch.object(
                Notifier,
                "_send_with_gio",
                return_value=__import__(
                    "plpower.notify", fromlist=["NotificationResult"]
                ).NotificationResult(False, "no session"),
            ),
            patch("shutil.which", return_value=None),
        ):
            self.assertFalse(Notifier().send("test", "test").success)


class InstallerTests(unittest.TestCase):
    def test_distros(self):
        for distro, family in [
            ("fedora", "fedora"),
            ("rhel", "fedora"),
            ("debian", "debian"),
            ("ubuntu", "debian"),
            ("zorin", "debian"),
            ("linuxmint", "debian"),
            ("arch", "arch"),
            ("opensuse-tumbleweed", "suse"),
        ]:
            self.assertEqual(installer.distro_family({"ID": distro}), family)
            self.assertTrue(installer.dependency_command(family, "keep"))

    def test_keep_backend(self):
        for family in ("fedora", "debian", "arch", "suse"):
            command = installer.dependency_command(family, "keep")
            self.assertNotIn("tuned", command)
            self.assertNotIn("power-profiles-daemon", command)

    def test_distro_like(self):
        self.assertEqual(
            installer.distro_family({"ID": "example", "ID_LIKE": "rhel fedora"}), "fedora"
        )
        with self.assertRaises(ValueError):
            installer.dependency_command("unknown", "keep")

    def test_install_uninstall_home_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="plpower home ") as tmp:
            home = Path(tmp)
            with (
                patch.object(Path, "home", return_value=home),
                patch("os.geteuid", return_value=1000),
                patch("shutil.which", return_value=None),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(installer.main(["--no-enable-extension"]), 0)
                launcher = home / ".local/bin/plpower"
                result = subprocess.run(
                    [str(launcher), "status", "--json"], capture_output=True, text=True
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["application"], "PLPower")
                self.assertTrue(
                    (
                        home / ".local/share/gnome-shell/extensions/plpower@plpower.id/extension.js"
                    ).is_file()
                )
                self.assertEqual(installer.main(["--uninstall"]), 0)
                self.assertFalse(launcher.exists())

    def test_helper_rejects_invalid_action(self):
        for args in ([], ["arbitrary"], ["threshold-60", "/tmp/anything"]):
            result = subprocess.run(
                ["sh", str(ROOT / "data/plpower-power-helper"), *args], capture_output=True
            )
            self.assertEqual(result.returncode, 2)

    def test_metadata(self):
        meta = json.loads((ROOT / "gnome-extension/plpower@plpower.id/metadata.json").read_text())
        self.assertEqual(meta["uuid"], "plpower@plpower.id")
        self.assertIn("45", meta["shell-version"])
        self.assertIn("51", meta["shell-version"])


if __name__ == "__main__":
    unittest.main()
