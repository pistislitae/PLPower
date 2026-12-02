"""Offline gallery of actual application captures bundled with the Flatpak."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID


def screenshot_directory() -> Path:
    installed = Path("/app/share/plpower/screenshots")
    if installed.is_dir():
        return installed
    return Path(__file__).resolve().parents[1] / "data/screenshots"


def run_gallery() -> int:
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("Galeri screenshot memerlukan sesi X11 atau Wayland.", file=sys.stderr)
        return 2
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gio, Gtk
    except (ImportError, ValueError) as exc:
        print(f"GTK4/Libadwaita tidak tersedia: {exc}", file=sys.stderr)
        return 2

    class GalleryApplication(Adw.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID + ".Screenshots", flags=Gio.ApplicationFlags(0))
            self.window = None

        def do_activate(self):
            if self.window is not None:
                self.window.present()
                return
            self.window = Adw.ApplicationWindow(application=self, title="Screenshot PLPower")
            self.window.set_default_size(700, 820)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            header = Adw.HeaderBar()
            box.append(header)
            description = Gtk.Label(
                label="Tangkapan aplikasi nyata pada sesi uji. Tidak ada data baterai simulasi.\n"
                "Kondisi perangkat Anda dapat berbeda. Screenshot tersedia offline.",
                wrap=True,
                margin_start=16,
                margin_end=16,
            )
            box.append(description)
            stack = Gtk.Stack(vexpand=True)
            for theme, label in (("light", "Terang"), ("dark", "Gelap")):
                image = screenshot_directory() / f"plpower-{theme}.png"
                if not image.is_file():
                    child = Gtk.Label(label="Screenshot belum disertakan dalam instalasi ini.")
                else:
                    child = Gtk.Picture.new_for_filename(str(image))
                    child.set_can_shrink(True)
                    child.set_keep_aspect_ratio(True)
                stack.add_titled(child, theme, label)
            switcher = Gtk.StackSwitcher(stack=stack, halign=Gtk.Align.CENTER)
            box.append(switcher)
            box.append(stack)
            self.window.set_content(box)
            self.window.present()

    return GalleryApplication().run([sys.argv[0]])
