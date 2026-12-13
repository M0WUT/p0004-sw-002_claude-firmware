#!/usr/bin/env python3
"""Generate the Icon Window's font (issue #71): lib/services/src/gte/icon_font_12.c.

Run by hand when the glyphs change; the build uses the committed .c file and needs no
Node. Needs Node (npx) and internet access:

    python3 scripts/icon_font.py

The glyphs come from the Font Awesome 5 Free file that LVGL's own built-in symbols are
made from, taken from LVGL's repository at the version this firmware uses, and are
converted by a pinned lv_font_conv with the options LVGL uses for its built-in fonts.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

LVGL_VERSION = "v9.6.0"  # platformio.ini's lvgl/lvgl
FONT_URL = (
    f"https://raw.githubusercontent.com/lvgl/lvgl/{LVGL_VERSION}/scripts/generators/"
    "built_in_font/FontAwesome5-Solid%2BBrands%2BRegular.woff"
)
FONT_SHA256 = "f4e42f6cd69e5dbdcccc0f2f5be136cebde0e427641e45403bf9173a92da95f4"
LV_FONT_CONV = "lv_font_conv@1.5.3"
NAME = "gte_icon_font_12"
SIZE, BPP = 12, 4

# Font Awesome 5 Free names and code points, in Icon Window slot order. Keep in step
# with ui_service.cc's kIconSlots (test_harness.py checks).
GLYPHS = {
    "circle": 0xF111,
    "desktop": 0xF108,
    "network-wired": 0xF6FF,
    "satellite": 0xF7BF,
    "sd-card": 0xF7C2,
    "usb": 0xF287,
    "thermometer-full": 0xF2C7,
    "exclamation-triangle": 0xF071,
}

OUT = Path(__file__).resolve().parent.parent / "lib/services/src/gte/icon_font_12.c"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        woff = Path(tmp) / "FontAwesome5-Solid+Brands+Regular.woff"
        with urllib.request.urlopen(FONT_URL, timeout=60) as r:
            woff.write_bytes(r.read())
        got = hashlib.sha256(woff.read_bytes()).hexdigest()
        if got != FONT_SHA256:
            print(f"unexpected font file (sha256 {got})", file=sys.stderr)
            return 1
        ranges = ",".join(f"{cp:#x}" for cp in GLYPHS.values())
        subprocess.run(
            [
                "npx",
                "--yes",
                LV_FONT_CONV,
                "--no-compress",
                "--no-prefilter",
                "--bpp",
                str(BPP),
                "--size",
                str(SIZE),
                "--font",
                str(woff),
                "-r",
                ranges,
                "--format",
                "lvgl",
                "--lv-font-name",
                NAME,
                "--force-fast-kern-format",
                "-o",
                OUT.name,
            ],
            cwd=OUT.parent,
            check=True,
        )
    text = OUT.read_text()
    # The temporary directory's path, in the Opts line, would differ every run.
    text = text.replace(str(woff), woff.name)
    # GTE's build finds LVGL as <lvgl.h> (platformio.ini).
    start = text.index("#ifdef LV_LVGL_H_INCLUDE_SIMPLE")
    end = text.index("#endif", start) + len("#endif")
    text = text[:start] + "#include <lvgl.h>" + text[end:]
    names = ", ".join(f"{n} U+{cp:04X}" for n, cp in GLYPHS.items())
    header = (
        "/* The Icon Window's font (issue #71), made by scripts/icon_font.py: do not "
        "edit.\n"
        f" * Font Awesome 5 Free from LVGL {LVGL_VERSION} "
        f"(sha256 {FONT_SHA256}),\n"
        f" * converted by {LV_FONT_CONV}.\n"
        f" * Glyphs: {names}.\n"
        " */\n"
    )
    OUT.write_text(header + text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
