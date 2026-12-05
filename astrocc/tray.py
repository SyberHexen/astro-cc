# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""Tray icon (XApp.StatusIcon) with headset battery, quick EQ switch and low-battery alerts."""

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("XApp", "1.0")
from gi.repository import Gtk, XApp  # noqa: E402

try:
    gi.require_version("Notify", "0.7")
    from gi.repository import Notify  # noqa: E402
except (ImportError, ValueError):
    Notify = None

from . import a50, icons  # noqa: E402

# "both": mix gauge icon + battery %   "battery": battery icon + %   "mix": gauge icon only
# "stack": battery icon, label = battery % with a V▮▮▯▯G mix bar on a second line
LABEL_MODES = ("both", "battery", "mix", "stack")


def mix_split(mix):
    """(game %, voice %) from the 0..255 mix (0 = all voice, 255 = all game)."""
    game = round(mix * 100 / 255)
    return game, 100 - game


def mix_bar(mix, width=10, ends=("Voice ", " Game")):
    filled = round(mix * width / 255)
    return ends[0] + "▮" * filled + "▯" * (width - filled) + ends[1]


DEFAULT_LEVELS = (15, 5)  # (low, critical): notify once per discharge when crossing these


def battery_icon(pct, charging):
    level = min(100, max(0, int(round(pct / 10.0)) * 10))
    return f"battery-level-{level}{'-charging' if charging else ''}-symbolic"


class Tray:
    def __init__(self, app):
        self.app = app
        try:
            if icons.ensure_installed():
                Gtk.IconTheme.get_default().rescan_if_needed()
        except OSError as e:
            print(f"could not install gauge icons: {e}")
        self.icon = XApp.StatusIcon()
        self.icon.set_name("astro-cc")
        self.icon.set_icon_name("audio-headset-symbolic")
        self.icon.set_tooltip_text("ASTRO A50: searching for the base station…")
        self.icon.connect("activate", self._on_activate)
        self.notified = set()
        self.notifications = True
        self.levels = DEFAULT_LEVELS
        self.label_mode = "both"
        self.last = None
        self.presets = ["1", "2", "3"]
        self.current_preset = None
        self._updating_menu = False
        if Notify and not Notify.is_initted():
            Notify.init("ASTRO A50")
        self._build_menu()

    # ---- menu ----------------------------------------------------------
    def _build_menu(self):
        menu = Gtk.Menu()
        self.status_item = Gtk.MenuItem(label="Searching…")
        self.status_item.set_sensitive(False)
        menu.append(self.status_item)
        self.mix_item = Gtk.MenuItem(label="")
        self.mix_item.set_sensitive(False)
        menu.append(self.mix_item)
        menu.append(Gtk.SeparatorMenuItem())
        self.preset_items = []
        group = None
        for i in range(a50.EQ_PRESETS):
            item = Gtk.RadioMenuItem.new_with_label_from_widget(group, f"EQ {i + 1}")
            group = group or item
            item.connect("toggled", self._on_preset, i)
            menu.append(item)
            self.preset_items.append(item)
        menu.append(Gtk.SeparatorMenuItem())
        open_item = Gtk.MenuItem(label="Open settings")
        open_item.connect("activate", lambda *_: self.app.show_window())
        menu.append(open_item)
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda *_: self.app.quit())
        menu.append(quit_item)
        menu.show_all()
        self.menu = menu
        self.icon.set_secondary_menu(menu)
        self._set_presets_sensitive(False)

    def _set_presets_sensitive(self, ok):
        for item in self.preset_items:
            item.set_sensitive(ok)

    def _on_preset(self, item, idx):
        if self._updating_menu or not item.get_active() or idx == self.current_preset:
            return
        self.current_preset = idx
        self.app.set_eq_preset(idx)

    def _on_activate(self, _icon, button, _time):
        if button == 1:
            self.app.toggle_window()

    # ---- updates from the app ---------------------------------------------
    def set_presets(self, names, current):
        self.presets = names
        self._updating_menu = True
        for i, item in enumerate(self.preset_items):
            item.set_label(f"EQ {i + 1}: {names[i]}")
        self._select_preset(current)
        self._updating_menu = False
        self._set_presets_sensitive(True)

    def _select_preset(self, current):
        if current is None:
            return
        self.current_preset = current
        prev = self._updating_menu
        self._updating_menu = True
        self.preset_items[current].set_active(True)
        self._updating_menu = prev

    def disconnected(self, why):
        self.last = None
        self.icon.set_icon_name("audio-headset-symbolic")
        self.icon.set_label("")
        self.icon.set_tooltip_text("ASTRO A50: base station not connected")
        self.status_item.set_label("Base station not connected")
        self.mix_item.hide()
        self._set_presets_sensitive(False)

    def update(self, poll):
        pct, charging = poll["battery"]
        st = poll["status"]
        if "eq_current" in poll:
            self._select_preset(poll["eq_current"])
        game, voice = mix_split(poll["mix"])
        mix_text = f"Game {game}% / Voice {voice}%"
        if not st.on and not st.docked:
            self.icon.set_icon_name("audio-headset-symbolic")
            self.icon.set_label("")
            text = f"Headset off (last battery {pct}%)"
            mix_line = ""
            self.mix_item.hide()
        else:
            bolt = " ⚡" if charging else ""
            if self.label_mode == "battery":
                self.icon.set_icon_name(battery_icon(pct, charging))
                self.icon.set_label(f"{pct}%")
            elif self.label_mode == "stack":
                try:
                    from . import trayimage
                    self.icon.set_icon_name(trayimage.render(pct, charging, poll["mix"]))
                    self.icon.set_label("")
                except Exception as e:  # fall back to the two-line text label
                    print(f"tray image failed: {e}")
                    self.icon.set_icon_name(battery_icon(pct, charging))
                    self.icon.set_label(f"{pct}%\n{mix_bar(poll['mix'], 6, ('V', 'G'))}")
            else:
                self.icon.set_icon_name(icons.icon_name(poll["mix"]))
                self.icon.set_label(f"{pct}%{bolt}" if self.label_mode == "both" else "")
            state = "charging" if charging else "docked" if st.docked else "on"
            text = f"Headset {state}, battery {pct}%"
            mix_line = f"\n{mix_text}\n{mix_bar(poll['mix'])}"
            self.mix_item.set_label(f"Mix: {mix_text}")
            self.mix_item.show()
        preset = ""
        if self.current_preset is not None:
            preset = f"\nEQ {self.current_preset + 1}: {self.presets[self.current_preset]}"
        self.icon.set_tooltip_text(f"ASTRO A50\n{text}{mix_line}{preset}")
        self.status_item.set_label(text)
        self._check_low(pct, charging, st.on and not st.docked)
        self.last = poll

    def _check_low(self, pct, charging, in_use):
        levels = self.levels
        if charging or pct > max(levels):
            self.notified.clear()
            return
        if not in_use:
            return
        for level in sorted(levels):
            if pct <= level and level not in self.notified:
                self.notified.update(l for l in levels if l >= level)
                self._notify(f"Headset battery low: {pct}%",
                             "Dock the headset or plug it in to charge.",
                             critical=level == min(levels))
                break

    def _notify(self, summary, body, critical=False):
        if not Notify or not self.notifications:
            return
        n = Notify.Notification.new(summary, body, battery_icon(0, False))
        n.set_urgency(Notify.Urgency.CRITICAL if critical else Notify.Urgency.NORMAL)
        try:
            n.show()
        except Exception:
            pass

    def destroy(self):
        self.icon.set_visible(False)
        self.icon = None
