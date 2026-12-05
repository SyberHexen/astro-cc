# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""Generated symbolic tray icons: a small gauge whose needle shows the game/voice mix.

Voice is on the left end of the arc, game on the right, a tick marks the middle. The icons
are installed as `astro-cc-mix-<game %>-symbolic` into the user's hicolor theme so the panel
recolours them like any other symbolic icon.
"""

import math
import os

from gi.repository import GLib

STEP = 5  # game % per icon
VERSION = "9"  # bump to regenerate after a design change
PREFIX = "astro-cc-mix"

# 16x16 viewBox. Symbolic icons are recoloured by *filling* every shape with the panel colour
# (strokes are ignored), so everything here is a filled shape.
# 270 degree speedometer: voice at lower left (225 deg), game at lower right (-45 deg), the gap
# at the top marks 50/50. It spans the full width and ~14 px of the height, like other tray icons.
SWEEP_START, SWEEP = math.radians(225), math.radians(270)
R_OUT, R_IN = 7.9, 6.1  # arc band
CX = 8.0
CY = 8.0 + (R_OUT - R_OUT * math.sin(math.radians(45))) / 2  # centre the arc vertically
HUB = 1.7
COLOR = "#bebebe"  # symbolic icons use this grey; the theme replaces it


def icon_name(mix):
    """Icon for a 0..255 mix value (0 = all voice, 255 = all game)."""
    game = round(mix * 100 / 255)
    return f"{PREFIX}{VERSION}-{min(100, round(game / STEP) * STEP):03d}-symbolic"


def _pt(angle, r):
    return CX + r * math.cos(angle), CY - r * math.sin(angle)


def _band(a_from, a_to):
    """Filled arc segment between two angles (a_from > a_to, drawn clockwise on screen)."""
    large = 1 if (a_from - a_to) > math.pi else 0
    o1, o2 = _pt(a_from, R_OUT), _pt(a_to, R_OUT)
    i1, i2 = _pt(a_from, R_IN), _pt(a_to, R_IN)
    return (f"M {o1[0]:.2f} {o1[1]:.2f} A {R_OUT} {R_OUT} 0 {large} 1 {o2[0]:.2f} {o2[1]:.2f} "
            f"L {i2[0]:.2f} {i2[1]:.2f} A {R_IN} {R_IN} 0 {large} 0 {i1[0]:.2f} {i1[1]:.2f} Z ")


def svg(game_pct):
    a = SWEEP_START - SWEEP * game_pct / 100.0
    tip = _pt(a, R_IN - 0.6)  # stop short of the arc so the needle stays readable
    b1 = _pt(a + math.pi / 2, 1.3)
    b2 = _pt(a - math.pi / 2, 1.3)
    g = 0.5 / R_IN  # half-gap angle at the top (centre mark)
    top = math.pi / 2
    band = _band(SWEEP_START, top + g) + _band(top - g, SWEEP_START - SWEEP)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- astro-cc v{VERSION} -->
<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">
  <path d="{band}" fill="{COLOR}"/>
  <path d="M {tip[0]:.2f} {tip[1]:.2f} L {b1[0]:.2f} {b1[1]:.2f} L {b2[0]:.2f} {b2[1]:.2f} Z" fill="{COLOR}"/>
  <circle cx="{CX}" cy="{CY:.2f}" r="{HUB}" fill="{COLOR}"/>
</svg>
"""


def icon_dir():
    return os.path.join(GLib.get_user_data_dir(), "icons", "hicolor", "scalable", "status")


def ensure_installed():
    """Write the gauge icons if missing or from an older design. Returns True if written."""
    d = icon_dir()
    stamp = os.path.join(d, f".{PREFIX}-version")
    try:
        with open(stamp) as f:
            if f.read().strip() == VERSION:
                return False
    except OSError:
        pass
    os.makedirs(d, exist_ok=True)
    # The version is part of the icon name: the panel caches icons by name, so a redesign
    # needs new names. Remove older generations.
    for old in os.listdir(d):
        if old.startswith(PREFIX) and old.endswith("-symbolic.svg"):
            os.remove(os.path.join(d, old))
    for pct in range(0, 101, STEP):
        with open(os.path.join(d, f"{PREFIX}{VERSION}-{pct:03d}-symbolic.svg"), "w") as f:
            f.write(svg(pct))
    with open(stamp, "w") as f:
        f.write(VERSION)
    # let running icon themes notice the new files
    os.utime(os.path.dirname(os.path.dirname(d)), None)
    return True
