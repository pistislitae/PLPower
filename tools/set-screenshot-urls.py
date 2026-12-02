"""Attach screenshot URLs after a real public repository exists.

CI passes the immutable commit URL for its own repository. Offline builds keep
an in-app gallery; no invented/broken store URLs are written by default.
"""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def screenshot_element(base_url: str, directory: Path) -> ET.Element:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Use a public HTTPS base URL without credentials, query or fragment.")
    screenshots = ET.Element("screenshots")
    for theme, caption in (
        ("light", "PLPower in light mode — actual test session"),
        ("dark", "PLPower in dark mode — actual test session"),
    ):
        image = directory / f"plpower-{theme}.png"
        data = image.read_bytes()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Not a PNG screenshot: " + str(image))
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        if width < 624 or height < 351:
            raise ValueError("Screenshot is too small for the store.")
        screenshot = ET.SubElement(
            screenshots, "screenshot", {"type": "default"} if theme == "light" else {}
        )
        ET.SubElement(screenshot, "caption").text = caption
        ET.SubElement(
            screenshot, "image", type="source", width=str(width), height=str(height)
        ).text = base_url.rstrip("/") + "/" + image.name
    return screenshots


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    args = parser.parse_args()
    path = ROOT / "data/id.plpower.PLPower.metainfo.xml"
    tree = ET.parse(path)
    component = tree.getroot()
    for old in list(component.findall("screenshots")):
        component.remove(old)
    component.append(screenshot_element(args.base_url, ROOT / "data/screenshots"))
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)
    print(
        "AppStream screenshot URLs attached. Verify that the public URLs are reachable before publishing."
    )


if __name__ == "__main__":
    main()
