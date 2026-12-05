# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""Wide tray image: battery icon + percentage on top, V▮▮▯▯G game/voice bar below.

The Cinnamon xapp-status applet lets full-colour *image files* grow horizontally in a
horizontal panel (symbolic icons stay square, labels sit beside the icon), so this layout
has to be drawn as one picture. Full-colour images aren't recoloured by the panel theme;
COLOR matches the bold white panel labels of the Vivaldi-ZorinOS / Mint-Y dark panels.
"""

import os

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GLib, Pango, PangoCairo  # noqa: E402

VERSION = "10"
HEIGHT = 64  # rendered size; the panel scales it to its icon height
BOXES = 5
COLOR = (1.0, 1.0, 1.0, 1.0)
DIM = (1.0, 1.0, 1.0, 0.35)
FONT = "Sans Bold"


def _cache_dir():
    return os.path.join(GLib.get_user_cache_dir(), "astro-cc", "tray")


def _text_layout(cr, text, px):
    layout = PangoCairo.create_layout(cr)
    desc = Pango.FontDescription.from_string(FONT)
    desc.set_absolute_size(px * Pango.SCALE)
    layout.set_font_description(desc)
    layout.set_text(text, -1)
    ink, logical = layout.get_pixel_extents()
    return layout, ink


def _battery(cr, x, y, w, h, pct, charging):
    """Horizontal battery outline with a fill level."""
    lw = max(2.0, h * 0.12)
    nub_w = w * 0.08
    body_w = w - nub_w
    cr.set_line_width(lw)
    cr.set_source_rgba(*COLOR)
    cr.rectangle(x + lw / 2, y + lw / 2, body_w - lw, h - lw)
    cr.stroke()
    cr.rectangle(x + body_w, y + h * 0.3, nub_w, h * 0.4)
    cr.fill()
    pad = lw * 1.6
    inner_w = (body_w - 2 * pad) * max(0.0, min(1.0, pct / 100.0))
    if inner_w > 0:
        # while charging the level is dimmed so the bolt on top stands out
        cr.set_source_rgba(*(DIM if charging else COLOR))
        cr.rectangle(x + pad, y + pad, inner_w, h - 2 * pad)
        cr.fill()
    if charging:
        cx, cy = x + body_w / 2, y + h / 2
        s = h * 0.44  # bolt half-height: fits inside the outline
        bolt = ((0.26, -1.0), (-0.62, 0.18), (0.06, 0.18), (-0.26, 1.0), (0.62, -0.18), (-0.06, -0.18))

        def path():
            pts = [(cx + bx * s, cy + by * s) for bx, by in bolt]
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.close_path()

        # clear a thin gap around the bolt so it reads against the outline and fill
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(lw * 1.2)
        path()
        cr.stroke()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgba(*COLOR)
        path()
        cr.fill()
    cr.set_source_rgba(*COLOR)


def render(pct, charging, mix):
    """Return the path of a PNG for these values (cached by value)."""
    filled = round(mix * BOXES / 255)
    name = f"stack{VERSION}-{pct:03d}-{int(charging)}-{filled}.png"
    d = _cache_dir()
    path = os.path.join(d, name)
    if os.path.exists(path):
        return path
    os.makedirs(d, exist_ok=True)

    H = HEIGHT
    row = H / 2
    # measure
    tmp = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
    tcr = cairo.Context(tmp)
    pct_layout, pct_ink = _text_layout(tcr, f"{pct}%", row * 0.78)
    v_layout, v_ink = _text_layout(tcr, "V", row * 0.78)
    g_layout, g_ink = _text_layout(tcr, "G", row * 0.78)
    bat_h = row * 0.84
    bat_w = bat_h * 1.9
    gap = row * 0.18
    top_w = bat_w + gap + pct_ink.width
    # squares sized so the bottom row is as wide as the top row at "100%" (a fixed
    # reference, so the bar doesn't change size when the percentage loses a digit)
    _ref_layout, ref_ink = _text_layout(tcr, "100%", row * 0.78)
    ref_top_w = bat_w + gap + ref_ink.width
    room = ref_top_w - v_ink.width - g_ink.width - 2 * gap
    box = min(row * 0.52, room / (BOXES + (BOXES - 1) * 0.28))
    box_gap = box * 0.28
    bar_w = BOXES * box + (BOXES - 1) * box_gap
    bot_w = v_ink.width + gap + bar_w + gap + g_ink.width
    W = int(max(top_w, bot_w) + 4)

    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(surf)
    cr.set_source_rgba(*COLOR)

    # top row, centred
    x = (W - top_w) / 2
    _battery(cr, x, (row - bat_h) / 2 + 1, bat_w, bat_h, pct, charging)
    cr.set_source_rgba(*COLOR)
    x += bat_w + gap
    cr.move_to(x - pct_ink.x, (row - pct_ink.height) / 2 - pct_ink.y + 1)
    PangoCairo.show_layout(cr, pct_layout)

    # bottom row, centred: V ▮▮▯▯ G
    y0 = row
    x = (W - bot_w) / 2
    cr.move_to(x - v_ink.x, y0 + (row - v_ink.height) / 2 - v_ink.y)
    PangoCairo.show_layout(cr, v_layout)
    x += v_ink.width + gap
    by = y0 + (row - box) / 2
    for i in range(BOXES):
        cr.set_source_rgba(*(COLOR if i < filled else DIM))
        cr.rectangle(x + i * (box + box_gap), by, box, box)
        cr.fill()
    cr.set_source_rgba(*COLOR)
    x += bar_w + gap
    cr.move_to(x - g_ink.x, y0 + (row - g_ink.height) / 2 - g_ink.y)
    PangoCairo.show_layout(cr, g_layout)

    surf.write_to_png(path + ".tmp")
    os.replace(path + ".tmp", path)
    _prune(d, keep=path)
    return path


def _prune(d, keep, max_files=40):
    """Drop old renders; the panel caches by path, so new values always get new files."""
    try:
        files = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".png")),
                       key=os.path.getmtime)
    except OSError:
        return
    for f in files[:-max_files]:
        if f != keep:
            try:
                os.remove(f)
            except OSError:
                pass
