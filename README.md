# PLPower 0.3.0 — Flatpak

GTK4/Libadwaita power control for Linux. Application ID: `id.plpower.PLPower`.
The application is a Flatpak; low-level battery writes and the GNOME Shell
indicator are **optional host integrations**, not sandbox escapes.

## Install the application

Install Flatpak and your desktop's xdg-desktop-portal backend using your distro.
Then, as your normal desktop user:

```sh
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user ./PLPower-0.3.0-x86_64.flatpak
flatpak run id.plpower.PLPower
```

The bundle does not contain the multi-gigabyte GNOME runtime: Flatpak downloads
it from Flathub on first installation. Internet is needed for that installation,
not for running PLPower. Match the bundle architecture to your machine.

Flatpak exports the application-menu launcher and icons automatically. Logout /
login if the desktop has not refreshed the menu. No manual `/home/name` paths.
Do not install the bundle with sudo unless you deliberately want system scope.

CLI: `flatpak run id.plpower.PLPower status --json`, `hemat`, `normal`, `performa`,
`cas60`, `cas100`, `doctor`, `notify-test`, `tray`, `session --json`,
`panel --format json`, `panel --format text`, `screenshots`.

## Optional integration on the HOST, outside Flatpak

Review the scripts before executing. For battery limits and CPU telemetry,
install Python 3.10+ with GI/GIO, Polkit (`pkcheck`), D-Bus and systemd on the host:

```sh
sudo sh tools/install-host.sh
```

The root-owned host service accepts only telemetry reads and fixed limits
60/100. Writes require Polkit administrator authentication. It accepts no
caller-provided filesystem paths or arbitrary commands. Hardware/kernel support
is still required. Lenovo conservation mode is generally around 55–60%, not an
exact configurable threshold. Sensors/limits target the first supported battery.
The setting is not automatically reapplied after reboot.

For a GNOME top-bar icon, or autostart of the SNI indicator on other desktops:

```sh
python3 tools/integrate-desktop.py
# For the optional GNOME extension explicitly: add --gnome-extension.
# GNOME: logout/login, then:
gnome-extensions enable plpower@plpower.id
```

GNOME Shell 45–51 is declared in the extension metadata; real Shell sessions
still require testing. Older GNOME needs a separate port, not a disabled version
check. A clean GNOME desktop **does not support a system tray by itself**.
The Flatpak cannot install a Shell extension or system service automatically.
Non-GNOME tray requires a StatusNotifierItem/dbusmenu host; the app reports an
error if none is present. The Flatpak SNI implementation does not need GTK3.

## Compatibility: what is and is not promised

- GUI/launcher: distributions supporting Flatpak + GNOME Platform 51, on the
  architecture built. Wayland and X11 permissions are included.
- Power profiles: host power-profiles-daemon, tuned-ppd (preferred), or TuneD
  D-Bus. Existing backend policy must authorize the operation. PLPower does not
  install competing power daemons or silently bypass their authorization.
- Battery: UPower; CPU temperature/charge controls via optional host service.
- Immutable distros and non-systemd hosts need their own supported method of
  deploying the host integration; GUI Flatpak does not require that service.
- No claim of all distributions, hardware, desktops or architectures being
  certified. Container unit tests do not emulate laptops or graphical sessions.
- This is a self-built, unsigned bundle, not a Flathub-reviewed publication.

## Screenshots are included in the Flatpak, offline

Use the **Lihat Screenshot Aplikasi** button or:

```sh
flatpak run id.plpower.PLPower screenshots
```

Light/dark PNGs in `/app/share/plpower/screenshots` are actual captures from the
installed Flatpak on a test X11 display. They show honestly that the sandbox
has no physical battery/backend/host service; no demonstration readings are
invented. Theme is forced only by the capture tool; the normal app follows the
system theme. Gallery needs no network access or file access permission.

For AppStream/software-center screenshots, publicly reachable HTTPS image URLs
are required. Local bundles have the offline gallery, not invented store URLs.
On a public GitHub push, Actions inserts raw URLs pointing to this repository's
actual immutable commit and committed PNGs using `tools/set-screenshot-urls.py`.
This does not by itself publish the app to Flathub or run any remote workflow.

## DE / WM / standalone compositor integration

The GTK app uses X11 or native Wayland and does not depend on GNOME Shell,
Plasma, a particular WM, a system tray, or Xwayland. A usable display, session
D-Bus and working Flatpak are still required. Window placement, decorations and
shortcut handling remain controlled by the DE/compositor.

`flatpak run id.plpower.PLPower autostart` chooses by **running capabilities**:

1. Active PLPower GNOME extension: do not duplicate it.
2. SNI watcher available: register a tray menu.
3. No tray: show the normal GTK control window.
4. No graphical session: fail explicitly and recommend the CLI.

An `XDG_CURRENT_DESKTOP=GNOME` label alone is no longer mistaken for a working
extension. An XEmbed-only tray is not an SNI host; use the GTK window/text panel
or install a compatible SNI bridge. The SNI icon includes ARGB pixel data so a
panel need not find the exported icon theme. The indicator re-registers when
its watcher restarts. No PLPower process installs or configures an entire panel.

| Session family (examples, not individually certified) | Entry point |
| --- | --- |
| GNOME | GTK window/launcher, optional PLPower Shell extension |
| Plasma, XFCE, Cinnamon, MATE, LXQt, Budgie, Pantheon, COSMIC and others | GTK/launcher; SNI only if the session supplies a compatible watcher |
| i3, bspwm, dwm, awesome, Qtile, Openbox and other X11 WMs | GTK via keybinding/command; optional text panel or SNI bridge |
| Sway, Hyprland, niri, river, labwc, Wayfire and other Wayland compositors | Native GTK Wayland window; optional Waybar or SNI-capable panel |
| A new/unknown DE or WM | Same protocol-based checks; no name allowlist |
| No display/session bus | CLI may still provide status; GUI/tray and some host APIs are unavailable |

Inspect what is actually running with:

```sh
flatpak run id.plpower.PLPower session --json
flatpak run id.plpower.PLPower doctor --json
```

Examples for Waybar, Polybar, i3, Sway, Hyprland and niri are in `integrations/`.
Merge the relevant snippet into your own configuration; they are not automatic
config overwrites, and not all have been tested inside their real WM.
For Eww/AGS or another panel, consume `status --json` or `panel --format json`.
For any WM supporting commands, bind a key to:

```sh
flatpak run id.plpower.PLPower gui
```

Bare WMs often do not process XDG autostart or provide an applications menu.
Run the autostart command in the WM's own startup config instead; do not enable
two separate startup mechanisms. Flatpak exports a launcher, but cannot create
a desktop menu in a WM that has no menu/launcher implementation.

Notifications use the portal first, then `org.freedesktop.Notifications` (for
example with a correctly configured dunst/mako). If neither service works, the
GUI still displays operation results in its toast; the CLI reports notification
failure separately from operation success. Desktop notifications and interactive
Polkit authorization require the corresponding daemon/agent in your session.
Choose portal backends suitable for your compositor. Export DISPLAY or
WAYLAND_DISPLAY and XDG session variables to the session bus activation
environment where your WM's setup requires it; PLPower does not rewrite it.

**No universal certification is claimed.** Local tests cover Xvfb/X11 and native
Wayland on headless Weston without Xwayland, plus mock SNI/notification services.
They do not prove that every DE, compositor version, GPU driver, input setup,
HiDPI configuration, firmware or hardware power policy works.

## Build and test locally

```sh
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
flatpak-builder --user --force-clean --disable-rofiles-fuse --repo=flatpak-repo flatpak-build flatpak/id.plpower.PLPower.json
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo flatpak-repo PLPower-x86_64.flatpak id.plpower.PLPower master
flatpak install --user ./PLPower-x86_64.flatpak
python3 -m unittest discover -s tests -v
GTK_A11Y=none NO_AT_BRIDGE=1 dbus-run-session -- xvfb-run -a /usr/bin/python3 tools/flatpak_smoke.py
GTK_A11Y=none NO_AT_BRIDGE=1 dbus-run-session -- /usr/bin/python3 tools/bus_smoke.py --flatpak
GTK_A11Y=none NO_AT_BRIDGE=1 dbus-run-session -- /usr/bin/python3 tools/wayland_smoke.py
```

`tools/bus_smoke.py` uses private mock D-Bus services; it does **not** change
host power settings. It validates D-Bus variants, portal notifications and the
SNI/dbusmenu protocol. It does not prove visible desktop notifications on every DE.

## GitHub Actions and safe publication

- `check.yml`: lint, format, typecheck, native tests and Python packaging.
- `flatpak.yml`: real Flatpak builds on x86_64 and aarch64 runners, installation,
  sandbox CLI/GUI and mock portal/SNI tests, exported launcher/icons, artifacts,
  and tag releases using the ephemeral `github.token`, not a PAT.
- `distros.yml`: Python logic tests on Fedora, RHEL UBI, Debian, Ubuntu, Arch, openSUSE
  containers. Ubuntu-derived Mint/Zorin installer mapping is unit-tested, not a
  separate full graphical OS test.
- Build workflows require network and available upstream SDK/runners. ARM and
  remote matrix jobs must be verified on GitHub; local x86_64 testing is not a
  substitute. SDK branch 51 is maintained upstream and can receive updates.

No GitHub token belongs in this repository, manifest, command argument or
workflow. Revoke any token posted in chat. Enable GitHub secret scanning and
push protection for the public repository; the included scanner catches common
patterns but is not a security guarantee. Public repositories expose their code,
commit history, build logs and artifacts; they cannot have private commits.

To publish from your own authenticated computer (review first):

```sh
gh auth login --web --scopes workflow
# Configure your own git author if not already configured.
sh tools/publish-github.sh YOUR_ACCOUNT/PLPower
```

This script creates a public repository, commits the source and pushes. It does
not embed tokens. A repo and remote Actions run are **not** created merely by
including these workflow files in a downloaded archive.

## Uninstall

```sh
python3 tools/integrate-desktop.py --uninstall
sudo sh tools/install-host.sh --uninstall
flatpak uninstall --user id.plpower.PLPower
```

The first two commands are needed only if those integrations were installed.
Stop the tray / log out first; disabling the Shell extension removes its icon.

## Icons and packaging

The source SVG and a monochrome symbolic SVG are included, with PNGs in 16, 24,
32, 48, 64, 128, 256 and 512 pixels. Desktop entry and AppStream metadata use the
same application ID. The source tar archive, not the Python wheel, contains the
Flatpak manifest, host service, icons and workflows.
