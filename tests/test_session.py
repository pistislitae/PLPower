import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from plpower.cli import main
from plpower.gallery import run_gallery, screenshot_directory
from plpower.session import (
    GNOME_INDICATOR,
    NOTIFICATIONS,
    PORTAL,
    SNI_WATCHER,
    capabilities,
    panel_payload,
    startup_action,
)

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "screenshot_urls", ROOT / "tools/set-screenshot-urls.py"
)
urls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(urls)


class SessionTests(unittest.TestCase):
    def test_no_desktop_allowlist(self):
        for desktop in (
            "GNOME",
            "KDE",
            "XFCE",
            "Cinnamon",
            "MATE",
            "LXQt",
            "LXDE",
            "Budgie",
            "Pantheon",
            "COSMIC",
            "i3",
            "sway",
            "Hyprland",
            "niri",
            "river",
            "labwc",
            "openbox",
            "awesome",
            "dwm",
            "bspwm",
            "qtile",
            "herbstluftwm",
            "unknown-new-compositor",
            "",
        ):
            env = {"XDG_CURRENT_DESKTOP": desktop, "DISPLAY": ":test"}
            self.assertEqual(startup_action(capabilities(env, {SNI_WATCHER})), "tray")
            self.assertEqual(startup_action(capabilities(env, set())), "gui")

    def test_wayland_without_x11(self):
        result = capabilities({"WAYLAND_DISPLAY": "wayland-test"}, set())
        self.assertEqual(result.display_backend, "wayland")
        self.assertEqual(startup_action(result), "gui")

    def test_x11_without_de(self):
        result = capabilities({"DISPLAY": ":99"}, set())
        self.assertEqual(result.display_backend, "x11")
        self.assertEqual(startup_action(result), "gui")

    def test_headless(self):
        result = capabilities({}, set())
        self.assertEqual(startup_action(result), "unavailable")

    def test_gnome_label_is_not_an_active_extension(self):
        result = capabilities(
            {"XDG_CURRENT_DESKTOP": "GNOME", "WAYLAND_DISPLAY": "wayland-0"}, set()
        )
        self.assertEqual(startup_action(result), "gui")

    def test_active_extension_avoids_duplicate_tray(self):
        self.assertEqual(
            startup_action(capabilities({}, {GNOME_INDICATOR, SNI_WATCHER})), "extension"
        )

    def test_capability_services(self):
        result = capabilities({}, {PORTAL, NOTIFICATIONS})
        self.assertTrue(result.portal_running)
        self.assertTrue(result.notifications_running)
        self.assertFalse(result.tray_running)

    def test_bus_error_is_explained(self):
        result = capabilities({"DISPLAY": ":99"}, set(), "No session bus")
        self.assertEqual(result.bus_error, "No session bus")
        self.assertEqual(startup_action(result), "gui")

    def test_failed_tray_falls_back_to_gui(self):
        session = capabilities({"DISPLAY": ":99"}, {SNI_WATCHER})
        with (
            patch("plpower.session.capabilities", return_value=session),
            patch("plpower.tray.run_tray", return_value=2),
            patch("plpower.gui.run_gui", return_value=0) as gui,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(main(["autostart"]), 0)
            gui.assert_called_once()

    def test_no_tray_direct_gui(self):
        session = capabilities({"DISPLAY": ":99"}, set())
        with (
            patch("plpower.session.capabilities", return_value=session),
            patch("plpower.tray.run_tray") as tray,
            patch("plpower.gui.run_gui", return_value=0) as gui,
        ):
            self.assertEqual(main(["autostart"]), 0)
            tray.assert_not_called()
            gui.assert_called_once()

    def test_headless_exit_is_explicit(self):
        with (
            patch("plpower.session.capabilities", return_value=capabilities({}, set())),
            contextlib.redirect_stderr(io.StringIO()) as output,
        ):
            self.assertEqual(main(["autostart"]), 2)
            self.assertIn("CLI", output.getvalue())

    def test_session_cli_json(self):
        session = capabilities({"WAYLAND_DISPLAY": "wayland-0"}, set())
        with (
            patch("plpower.session.capabilities", return_value=session),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(main(["session", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["startup_action"], "gui")

    def test_panel_one_line_json(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["panel"]), 0)
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertIn("text", json.loads(output.getvalue()))

    def test_panel_text(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["panel", "--format", "text"]), 0)
        self.assertTrue(output.getvalue().startswith("PLPower"))

    def test_panel_missing_data(self):
        self.assertEqual(panel_payload({})["class"], "unavailable")
        self.assertNotIn("None", panel_payload({})["text"])

    def test_panel_profile_and_capacity(self):
        payload = panel_payload(
            {"mode": "hemat", "mode_label": "Hemat Daya", "battery": {"capacity": 65}}
        )
        self.assertEqual(payload["text"], "PLPower 65%")
        self.assertEqual(payload["class"], "hemat")

    def test_malformed_panel_data(self):
        self.assertEqual(panel_payload({"mode": [], "battery": "missing"})["class"], "unavailable")


class ScreenshotTests(unittest.TestCase):
    def test_two_real_screenshot_files(self):
        for theme in ("light", "dark"):
            data = (screenshot_directory() / f"plpower-{theme}.png").read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertGreaterEqual(int.from_bytes(data[16:20], "big"), 624)
            self.assertGreaterEqual(int.from_bytes(data[20:24], "big"), 351)

    def test_gallery_no_display(self):
        with patch.dict("os.environ", {}, clear=True), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run_gallery(), 2)

    def test_screenshot_urls_generated_from_explicit_base(self):
        result = urls.screenshot_element(
            "https://example.org/public/screenshots", screenshot_directory()
        )
        self.assertEqual(len(result.findall("screenshot")), 2)
        self.assertEqual(result[0].get("type"), "default")
        self.assertEqual(
            result[0].find("image").text, "https://example.org/public/screenshots/plpower-light.png"
        )

    def test_screenshot_urls_reject_credentials_or_non_https(self):
        for url in (
            "http://example.org/",
            "file:///app/screenshots",
            "https://user:password@example.org/",
            "https://example.org/?token=something",
            "https://example.org/#anything",
        ):
            with self.assertRaises(ValueError):
                urls.screenshot_element(url, screenshot_directory())

    def test_flatpak_packages_gallery_files(self):
        manifest = json.loads((ROOT / "flatpak/id.plpower.PLPower.json").read_text())
        commands = manifest["modules"][0]["build-commands"]
        self.assertTrue(any("data/screenshots/*.png" in command for command in commands))


if __name__ == "__main__":
    unittest.main()
