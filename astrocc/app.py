# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""GTK 3 front end for ASTRO A50 Gen 4 settings."""

import copy
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import a50, config  # noqa: E402
from .worker import Worker  # noqa: E402

APP_ID = "io.github.astrocc"
WINDOW_POLL = 1.0
TRAY_POLL = 2.0  # the tray shows the live mix


def _scale(lo, hi, step=1, vertical=False, digits=0, inverted=False):
    adj = Gtk.Adjustment(value=lo, lower=lo, upper=hi, step_increment=step, page_increment=step * 5)
    s = Gtk.Scale(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                  adjustment=adj)
    s.set_digits(digits)
    s.set_inverted(inverted)
    s.set_value_pos(Gtk.PositionType.BOTTOM if vertical else Gtk.PositionType.RIGHT)
    if not vertical:
        s.set_hexpand(True)
    return s


def _frame(title, child):
    f = Gtk.Frame(label=title)
    for side in ("top", "bottom", "start", "end"):
        getattr(child, f"set_margin_{side}")(10)
    f.add(child)
    return f


def _radio_row(labels, on_toggle):
    box = Gtk.Box(spacing=6)
    group = None
    buttons = []
    for i, text in enumerate(labels):
        b = Gtk.RadioButton.new_with_label_from_widget(group, text)
        b.set_mode(False)  # look like toggle buttons
        group = group or b
        b.connect("toggled", lambda btn, i=i: btn.get_active() and on_toggle(i))
        box.pack_start(b, True, True, 0)
        buttons.append(b)
    return box, buttons


def _balance_text(v):
    game = round(v * 100 / 255)
    return f"Game {game}% / Voice {100 - game}%"


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="ASTRO A50")
        self.set_default_size(740, 580)
        self.set_icon_name("audio-headset")
        self.updating = False
        self.state = None

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(outer)

        # ---- top row -------------------------------------------------------
        top = Gtk.Box(spacing=12)
        top.set_border_width(10)
        self.dev_label = Gtk.Label(xalign=0)
        self.dev_label.set_markup("<b>Searching for ASTRO A50…</b>")
        self.headset_label = Gtk.Label(xalign=0)
        self.battery_bar = Gtk.LevelBar(min_value=0, max_value=100)
        self.battery_bar.set_size_request(110, -1)
        self.battery_bar.set_valign(Gtk.Align.CENTER)
        self.battery_label = Gtk.Label()
        self.spinner = Gtk.Spinner()
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.pack_start(self.dev_label, False, False, 0)
        left.pack_start(self.headset_label, False, False, 0)
        top.pack_start(left, True, True, 0)
        top.pack_start(Gtk.Image.new_from_icon_name("battery-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        top.pack_start(self.battery_bar, False, False, 0)
        top.pack_start(self.battery_label, False, False, 0)
        top.pack_start(self.spinner, False, False, 0)
        outer.pack_start(top, False, False, 0)

        self.infobar = Gtk.InfoBar()
        self.infobar.set_show_close_button(True)
        self.infobar.connect("response", lambda bar, _r: bar.set_revealed(False))
        self.info_label = Gtk.Label(xalign=0, wrap=True)
        self.infobar.get_content_area().add(self.info_label)
        self.infobar.set_revealed(False)
        outer.pack_start(self.infobar, False, False, 0)

        self.sliders = {}
        self.notebook = Gtk.Notebook()
        outer.pack_start(self.notebook, True, True, 0)
        self.notebook.append_page(self._build_eq(), Gtk.Label(label="Equalizer"))
        self.notebook.append_page(self._build_mic(), Gtk.Label(label="Microphone"))
        self.notebook.append_page(self._build_stream(), Gtk.Label(label="Stream Port"))
        self.notebook.append_page(self._build_device(), Gtk.Label(label="Device"))

        # ---- bottom action row -----------------------------------------------
        bottom = Gtk.Box(spacing=6)
        bottom.set_border_width(10)
        self.dirty_label = Gtk.Label(xalign=0)
        refresh = Gtk.Button(label="Reload")
        refresh.set_tooltip_text("Re-read everything from the base station")
        refresh.connect("clicked", lambda *_: self.worker.reload())
        self.revert_btn = Gtk.Button(label="Revert")
        self.revert_btn.set_tooltip_text("Restore the settings saved on the headset")
        self.revert_btn.connect("clicked", lambda *_: self._action("revert"))
        self.save_btn = Gtk.Button(label="Save to headset")
        self.save_btn.set_tooltip_text("Changes apply immediately; saving keeps them after a power cycle")
        self.save_btn.get_style_context().add_class("suggested-action")
        self.save_btn.connect("clicked", lambda *_: self._action("save"))
        bottom.pack_start(self.dirty_label, True, True, 0)
        bottom.pack_end(self.save_btn, False, False, 0)
        bottom.pack_end(self.revert_btn, False, False, 0)
        bottom.pack_end(refresh, False, False, 0)
        outer.pack_start(bottom, False, False, 0)
        self.controls = [self.notebook, refresh, self.revert_btn, self.save_btn]
        self._set_sensitive(False)
        self.worker = app.worker

    def _set_sensitive(self, ok):
        for w in self.controls:
            w.set_sensitive(ok)

    # ---- pages ----------------------------------------------------------------
    def _build_eq(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_border_width(10)

        box, self.eq_preset_buttons = _radio_row(["1", "2", "3"], self._on_eq_preset)
        page.pack_start(_frame("Active preset", box), False, False, 0)

        name_box = Gtk.Box(spacing=6)
        self.eq_name = Gtk.Entry(max_length=a50.EQ_NAME_MAX)
        self.eq_name.set_hexpand(True)
        rename = Gtk.Button(label="Rename")
        rename.connect("clicked", self._on_eq_rename)
        self.eq_name.connect("activate", self._on_eq_rename)
        name_box.pack_start(Gtk.Label(label="Name"), False, False, 0)
        name_box.pack_start(self.eq_name, True, True, 0)
        name_box.pack_start(rename, False, False, 0)

        grid = Gtk.Grid(column_spacing=14, row_spacing=6, column_homogeneous=True)
        self.eq_gain, self.eq_freq, self.eq_bw = [], [], []
        for b in range(a50.EQ_BANDS):
            kind = "Bass shelf" if b == 0 else "Treble shelf" if b == a50.EQ_BANDS - 1 else f"Band {b + 1}"
            grid.attach(Gtk.Label(label=kind), b, 0, 1, 1)
            s = _scale(a50.EQ_GAIN_MIN, a50.EQ_GAIN_MAX, vertical=True, inverted=True)
            s.set_size_request(-1, 200)
            s.add_mark(0, Gtk.PositionType.LEFT, None)
            s.connect("value-changed", self._on_eq_gain)
            grid.attach(s, b, 1, 1, 1)
            self.eq_gain.append(s)
            f = Gtk.SpinButton.new_with_range(a50.EQ_FREQ_MIN, a50.EQ_FREQ_MAX, 1)
            f.set_tooltip_text("Frequency (Hz)")
            grid.attach(f, b, 2, 1, 1)
            self.eq_freq.append(f)
            if b in a50.EQ_BW_BANDS:
                w = Gtk.SpinButton.new_with_range(a50.EQ_BW_MIN, a50.EQ_BW_MAX, 0.05)
                w.set_digits(2)
                w.set_tooltip_text("Bandwidth")
            else:
                w = Gtk.Label(label="shelf")
            grid.attach(w, b, 3, 1, 1)
            self.eq_bw.append(w)
        apply_bands = Gtk.Button(label="Apply frequencies / bandwidths")
        apply_bands.connect("clicked", self._on_eq_bands)
        btn_row = Gtk.Box()
        btn_row.pack_end(apply_bands, False, False, 0)

        edit = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        edit.pack_start(name_box, False, False, 0)
        edit.pack_start(grid, True, True, 0)
        edit.pack_start(btn_row, False, False, 0)
        page.pack_start(_frame("Preset settings (gain in dB)", edit), True, True, 0)
        return page

    def _build_mic(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_border_width(10)
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        for row, (sid, label) in enumerate(((a50.SLIDER_MIC_LEVEL, "USB mic level"),
                                            (a50.SLIDER_SIDETONE, "Sidetone"))):
            s = _scale(0, 100)
            s.connect("value-changed", lambda s, sid=sid: self._slider(sid, s))
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            grid.attach(s, 1, row, 1, 1)
            self.sliders[sid] = s
        page.pack_start(_frame("Levels", grid), False, False, 0)
        box, self.noise_buttons = _radio_row(a50.NOISE_GATES, self._on_noise_gate)
        page.pack_start(_frame("Noise gate", box), False, False, 0)
        box, self.miceq_buttons = _radio_row(a50.MIC_EQS, self._on_mic_eq)
        page.pack_start(_frame("Mic EQ", box), False, False, 0)
        return page

    def _build_stream(self):
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        for row, (sid, name) in enumerate(a50.STREAM_CHANNELS.items()):
            s = _scale(0, 100)
            s.connect("value-changed", lambda s, sid=sid: self._slider(sid, s))
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            grid.attach(s, 1, row, 1, 1)
            self.sliders[sid] = s
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.set_border_width(10)
        page.pack_start(_frame("Stream port output mix", grid), False, False, 0)
        return page

    def _build_device(self):
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        mix_box = Gtk.Box(spacing=6)
        self.mix_bar = Gtk.LevelBar(min_value=0, max_value=255)
        self.mix_bar.set_mode(Gtk.LevelBarMode.CONTINUOUS)
        # plain bar: no low/high colouring, it's a position not a level
        for name in ("low", "high", "full"):
            self.mix_bar.remove_offset_value(name)
        self.mix_bar.set_valign(Gtk.Align.CENTER)
        self.mix_bar.set_hexpand(True)
        self.mix_bar.set_tooltip_text("Set with the balance buttons on the headset")
        self.mix_label = Gtk.Label()
        self.mix_label.set_width_chars(24)
        mix_box.pack_start(Gtk.Label(label="Voice"), False, False, 0)
        mix_box.pack_start(self.mix_bar, True, True, 0)
        mix_box.pack_start(Gtk.Label(label="Game"), False, False, 0)
        mix_box.pack_start(self.mix_label, False, False, 0)
        bal_box = Gtk.Box(spacing=6)
        self.balance = _scale(0, 255)
        self.balance.set_draw_value(False)
        self.balance.add_mark(128, Gtk.PositionType.BOTTOM, None)
        self.balance_label = Gtk.Label()
        self.balance_label.set_width_chars(24)
        self.balance.connect("value-changed", self._on_balance)
        bal_box.pack_start(Gtk.Label(label="Voice"), False, False, 0)
        bal_box.pack_start(self.balance, True, True, 0)
        bal_box.pack_start(Gtk.Label(label="Game"), False, False, 0)
        bal_box.pack_start(self.balance_label, False, False, 0)
        self.alert = _scale(0, 100)
        self.alert.connect("value-changed",
                           lambda s: self._set("alert", "set_alert_volume", int(s.get_value())))
        self.power_off = Gtk.ComboBoxText()
        for m in a50.POWER_OFF_TIMES:
            self.power_off.append(str(m), f"{m} minutes")
        self.power_off.connect("changed", self._on_power_off)
        rows = [
            ("Live game/voice mix", mix_box),
            ("Default balance", bal_box),
            ("Alert tone volume", self.alert),
            ("Auto power-off", self.power_off),
        ]
        for r, (label, w) in enumerate(rows):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, r, 1, 1)
            w.set_hexpand(True)
            grid.attach(w, 1, r, 1, 1)
        self.fw_label = Gtk.Label(xalign=0, selectable=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_border_width(10)
        page.pack_start(_frame("Settings", grid), False, False, 0)
        page.pack_start(_frame("Firmware", self.fw_label), False, False, 0)
        page.pack_start(_frame("Application", self._build_prefs()), False, False, 0)
        return page

    def _build_prefs(self):
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        self.pref_switches = {}
        rows = (
            ("tray", "Show headset battery in the tray",
             "Closing this window keeps the app running in the tray"),
            ("autostart", "Start in the tray at login", None),
            ("notifications", "Low-battery notifications", None),
        )
        for r, (key, label, tip) in enumerate(rows):
            lbl = Gtk.Label(label=label, xalign=0)
            lbl.set_hexpand(True)
            sw = Gtk.Switch(halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
            if tip:
                lbl.set_tooltip_text(tip)
                sw.set_tooltip_text(tip)
            sw.connect("notify::active", self._on_pref, key)
            grid.attach(lbl, 0, r, 1, 1)
            grid.attach(sw, 1, r, 1, 1)
            self.pref_switches[key] = sw
        lv = Gtk.Box(spacing=6)
        self.pref_spins = {}
        for key, text in (("battery_low", "Warn at"), ("battery_critical", "% — critical at")):
            lv.pack_start(Gtk.Label(label=text), False, False, 0)
            sp = Gtk.SpinButton.new_with_range(1, 99, 1)
            sp.connect("value-changed", self._on_level, key)
            lv.pack_start(sp, False, False, 0)
            self.pref_spins[key] = sp
        lv.pack_start(Gtk.Label(label="%"), False, False, 0)
        lv.set_margin_start(18)
        grid.attach(lv, 0, len(rows), 2, 1)
        lab = Gtk.Label(label="Tray shows", xalign=0)
        self.tray_label_combo = Gtk.ComboBoxText(halign=Gtk.Align.END)
        for mode, text in (("both", "Mix gauge and battery %"),
                           ("stack", "Battery % with mix bar below"),
                           ("battery", "Battery icon and %"), ("mix", "Mix gauge only")):
            self.tray_label_combo.append(mode, text)
        self.tray_label_combo.connect("changed", self._on_tray_label)
        grid.attach(lab, 0, len(rows) + 1, 1, 1)
        grid.attach(self.tray_label_combo, 1, len(rows) + 1, 1, 1)
        self.sync_prefs()
        return grid

    def _on_tray_label(self, combo):
        if getattr(self, "_syncing_prefs", False) or not combo.get_active_id():
            return
        self.get_application().set_tray_label(combo.get_active_id())

    def _on_level(self, sp, key):
        if getattr(self, "_syncing_prefs", False):
            return
        low = int(self.pref_spins["battery_low"].get_value())
        crit = int(self.pref_spins["battery_critical"].get_value())
        if crit >= low:  # keep critical below low
            if key == "battery_low":
                crit = max(1, low - 1)
            else:
                low = min(99, crit + 1)
        self.get_application().set_levels(low, crit)
        self.sync_prefs()

    def sync_prefs(self):
        app = self.get_application()
        values = {
            "tray": app.tray is not None,
            "autostart": config.autostart_enabled(),
            "notifications": app.config.get("notifications"),
        }
        self._syncing_prefs = True
        for key, sw in self.pref_switches.items():
            sw.set_active(values[key])
        self.tray_label_combo.set_active_id(app.config.get("tray_label"))
        self.tray_label_combo.set_sensitive(values["tray"])
        notify = values["notifications"]
        for key, sp in self.pref_spins.items():
            sp.set_value(app.config.get(key))
            sp.set_sensitive(notify)
        self._syncing_prefs = False

    def _on_pref(self, sw, _pspec, key):
        if getattr(self, "_syncing_prefs", False):
            return
        try:
            self.get_application().set_pref(key, sw.get_active())
        except OSError as e:
            self.show_message(f"Could not change this setting: {e}", Gtk.MessageType.ERROR)
        self.sync_prefs()

    # ---- handlers ----------------------------------------------------------------
    def _set(self, key, fn, *args):
        if not self.updating:
            self.worker.submit(key, fn, *args)
            self.dirty_label.set_markup("<i>Unsaved changes</i>")

    def _action(self, name):
        self.worker.submit(name, name)
        self.dirty_label.set_markup("<i>Saving…</i>" if name == "save" else "<i>Reverting…</i>")

    def _live(self):
        return self.state["live"]

    def _slider(self, sid, scale):
        v = int(scale.get_value())
        if self.state and not self.updating:
            self._live()["sliders"][sid] = v
        self._set(f"slider{sid}", "set_slider", sid, v)

    def _current_preset(self):
        for i, b in enumerate(self.eq_preset_buttons):
            if b.get_active():
                return i
        return 0

    def _on_eq_preset(self, idx):
        if self.updating:
            return
        self._show_preset(idx)
        self._set("eq_preset", "set_eq_preset", idx)

    def _on_eq_gain(self, _scale):
        if self.updating or not self.state:
            return
        p = self._current_preset()
        gains = [int(s.get_value()) for s in self.eq_gain]
        self._live()["eq"][p].gains = gains
        self._set(f"eq_gains{p}", "set_eq_gains", p, gains)

    def _on_eq_bands(self, *_):
        if not self.state:
            return
        p = self._current_preset()
        preset = self._live()["eq"][p]
        for b in range(a50.EQ_BANDS):
            freq = int(self.eq_freq[b].get_value())
            w = self.eq_bw[b]
            bw = round(w.get_value(), 2) if isinstance(w, Gtk.SpinButton) else 0.0
            old = preset.bands[b]
            if freq != old.freq or abs(bw - old.bandwidth) > 0.005:
                preset.bands[b] = a50.EqBand(freq, bw)
                self._set(f"eq_band{p}.{b}", "set_eq_band", p, b, freq, bw)

    def _on_eq_rename(self, *_):
        if not self.state:
            return
        p = self._current_preset()
        name = self.eq_name.get_text().strip()
        if not name or not name.isascii():
            self.show_message(f"Preset names must be 1–{a50.EQ_NAME_MAX} plain ASCII characters.",
                              Gtk.MessageType.WARNING)
            return
        self._live()["eq"][p].name = name
        self.eq_preset_buttons[p].set_label(f"{p + 1}: {name}")
        self._set(f"eq_name{p}", "set_eq_name", p, name)

    def _on_noise_gate(self, idx):
        self._set("noise_gate", "set_noise_gate", idx)

    def _on_mic_eq(self, idx):
        self._set("mic_eq", "set_mic_eq", idx)

    def _on_balance(self, s):
        v = int(s.get_value())
        self.balance_label.set_text(_balance_text(v))
        self._set("balance", "set_balance", v)

    def _on_power_off(self, combo):
        if combo.get_active_id():
            self._set("power_off", "set_power_off", int(combo.get_active_id()))

    # ---- worker callbacks ------------------------------------------------------------
    def show_message(self, text, kind=Gtk.MessageType.INFO):
        self.info_label.set_text(text)
        self.infobar.set_message_type(kind)
        self.infobar.set_revealed(True)

    def on_connection(self, ok, detail):
        self._set_sensitive(ok)
        if ok:
            self.dev_label.set_markup(f"<b>ASTRO A50</b>  <small>{GLib.markup_escape_text(detail)}</small>")
        else:
            self.dev_label.set_markup("<b>No ASTRO A50 available</b> — waiting for the base station…")
            self.headset_label.set_text(detail or "")
            self.battery_bar.set_value(0)
            self.battery_label.set_text("")

    def on_busy(self, busy):
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    def on_error(self, text):
        print(text, file=sys.stderr)
        self.show_message(text.strip().splitlines()[-1], Gtk.MessageType.ERROR)

    def _show_preset(self, p):
        if not self.state:
            return
        prev = self.updating
        self.updating = True
        preset = self._live()["eq"][p]
        self.eq_name.set_text(preset.name)
        for b in range(a50.EQ_BANDS):
            self.eq_gain[b].set_value(preset.gains[b])
            self.eq_freq[b].set_value(preset.bands[b].freq)
            if isinstance(self.eq_bw[b], Gtk.SpinButton):
                self.eq_bw[b].set_value(preset.bands[b].bandwidth)
        self.updating = prev

    def on_poll(self, p):
        cur = p.get("eq_current")
        if self.state and cur is not None and cur != self._current_preset():
            self.updating = True
            self.eq_preset_buttons[cur].set_active(True)
            self._show_preset(cur)
            self.updating = False
        pct, charging = p["battery"]
        self.battery_bar.set_value(pct)
        self.battery_label.set_text(f"{pct}%" + (" ⚡" if charging else ""))
        self.mix_bar.set_value(p["mix"])
        self.mix_label.set_text(_balance_text(p["mix"]))
        st = p["status"]
        if st.docked:
            self.headset_label.set_text("Headset docked")
        elif st.on:
            self.headset_label.set_text("Headset on")
        else:
            self.headset_label.set_markup("<span foreground='#d08000'>Headset off</span> — "
                                          "headset settings apply once it is switched on")

    def on_state(self, st):
        st["saved"] = copy.deepcopy(st["saved"])
        self.state = st
        live = st["live"]
        self.updating = True
        info = st["info"]
        latest = " — latest release (20 Apr 2022)" if info.fw_version >= a50.LATEST_TX else ""
        hs = st["headset_fw"]
        hs_text = (f"{hs[0]}.{hs[1]}" + (" — latest release" if hs[0] >= a50.LATEST_RX else "")
                   if hs else "not reachable (switch the headset on)")
        radio = st["radio_minor"]
        if radio is None:
            self.show_message("The base station cannot talk to its radio chip (HID_ERROR_AVNERA_ERROR): "
                              "headset settings, battery and mix will not update. Unplug the base "
                              "station completely for 10 s to reset it.", Gtk.MessageType.WARNING)
        base_ver = f"{info.fw_version}.{radio}" if radio is not None else str(info.fw_version)
        self.fw_label.set_text(f"Base station: {base_ver}{latest}, built {info.fw_date}\n"
                               f"Headset: {hs_text}")
        for i, b in enumerate(self.eq_preset_buttons):
            b.set_label(f"{i + 1}: {live['eq'][i].name}")
        self.eq_preset_buttons[st["eq_current"]].set_active(True)
        self._show_preset(st["eq_current"])
        for sid, s in self.sliders.items():
            s.set_value(live["sliders"][sid])
        self.noise_buttons[live["noise_gate"]].set_active(True)
        self.miceq_buttons[live["mic_eq"]].set_active(True)
        self.balance.set_value(live["balance"])
        self.balance_label.set_text(_balance_text(live["balance"]))
        self.alert.set_value(live["alert"])
        self.power_off.set_active_id(str(live["power_off"]))
        self.updating = False
        self.dirty_label.set_markup("" if live == st["saved"] else "<i>Unsaved changes</i>")
        self.on_poll(st)


class App(Gtk.Application):
    """Owns the device worker; the window and the tray icon are views on it.

    `astro-cc --tray` keeps running in the tray; plain `astro-cc` opens the window
    (in the running instance if there is one).
    """

    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None
        self.tray = None
        self.worker = None
        self.config = config.Config()
        self.state = None
        self.connection = (False, None)
        self.last_poll = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.worker = Worker(self._on_state, self._on_poll, self._on_connection, self._on_busy,
                             self._on_error)
        self.worker.poll_interval = TRAY_POLL
        self.worker.start()

    def do_command_line(self, cmdline):
        args = cmdline.get_arguments()[1:]
        if "--tray" in args or self.config.get("tray"):
            self.enable_tray()
        if "--tray" not in args:
            self.show_window()
        return 0

    def do_shutdown(self):
        if self.worker:
            self.worker.stop()
        if self.tray:
            self.tray.destroy()
        Gtk.Application.do_shutdown(self)

    # ---- views ---------------------------------------------------------------
    def enable_tray(self):
        if self.tray:
            return
        try:
            from .tray import Tray
        except (ImportError, ValueError) as e:
            print(f"tray unavailable: {e}", file=sys.stderr)
            self.show_window()
            return
        self.tray = Tray(self)
        self.tray.notifications = self.config.get("notifications")
        self.tray.levels = (self.config.get("battery_low"), self.config.get("battery_critical"))
        if self.config.get("tray_label") in ("battery", "mix", "both", "stack"):
            self.tray.label_mode = self.config.get("tray_label")
        self.hold()
        ok, detail = self.connection
        if not ok:
            self.tray.disconnected(detail)
        if self.state:
            self._tray_state(self.state)
        if self.last_poll:
            self.tray.update(self.last_poll)

    def disable_tray(self):
        if not self.tray:
            return
        self.tray.destroy()
        self.tray = None
        self.release()
        if not (self.window and self.window.get_visible()):
            self.quit()

    def set_pref(self, key, value):
        """Called from the window's Application switches."""
        if key == "tray":
            self.config.set("tray", value)
            if value:
                self.enable_tray()
            else:
                config.set_autostart(False)  # nothing to start without the tray
                self.disable_tray()
        elif key == "autostart":
            config.set_autostart(value)
            if value and not self.tray:
                self.config.set("tray", True)
                self.enable_tray()
        elif key == "notifications":
            self.config.set("notifications", value)
            if self.tray:
                self.tray.notifications = value

    def set_tray_label(self, mode):
        self.config.set("tray_label", mode)
        if self.tray:
            self.tray.label_mode = mode
            if self.last_poll:
                self.tray.update(self.last_poll)

    def set_levels(self, low, critical):
        self.config.set("battery_low", low)
        self.config.set("battery_critical", critical)
        if self.tray:
            self.tray.levels = (low, critical)
            self.tray.notified.clear()

    def show_window(self):
        if not self.window:
            self.window = Window(self)
            self.window.connect("delete-event", self._on_window_delete)
            self.window.on_connection(*self.connection)
            if self.state:
                self.window.on_state(self.state)
            if self.last_poll:
                self.window.on_poll(self.last_poll)
        self.window.show_all()
        self.window.infobar.set_revealed(self.window.infobar.get_revealed())
        self.window.present()
        self.worker.set_poll_interval(WINDOW_POLL)

    def hide_window(self):
        if self.window:
            self.window.hide()
        self.worker.set_poll_interval(TRAY_POLL)

    def toggle_window(self):
        if self.window and self.window.get_visible():
            self.hide_window()
        else:
            self.show_window()

    def _on_window_delete(self, win, _event):
        if self.tray:
            self.hide_window()
            return True  # keep the window (and its state) for next time
        self.window = None
        return False

    def set_eq_preset(self, idx):
        if self.state:
            self.state["eq_current"] = idx
        if self.window and self.state:
            self.window.updating = True
            self.window.eq_preset_buttons[idx].set_active(True)
            self.window._show_preset(idx)
            self.window.updating = False
        self.worker.submit("eq_preset", "set_eq_preset", idx)

    # ---- worker callbacks -----------------------------------------------------
    def _tray_state(self, st):
        names = [p.name for p in st["live"]["eq"]]
        self.tray.set_presets(names, st["eq_current"])

    def _on_state(self, st):
        self.state = st
        if self.window:
            self.window.on_state(st)
        if self.tray:
            self._tray_state(st)
        self._on_poll({k: st[k] for k in ("status", "battery", "mix", "eq_current")})

    def _on_poll(self, p):
        prev = self.last_poll
        self.last_poll = p
        if self.state:
            self.state["eq_current"] = p.get("eq_current", self.state["eq_current"])
            # headset just switched on: re-read so its firmware/settings are current
            if prev and not prev["status"].on and p["status"].on:
                self.worker.reload()
        if self.window:
            self.window.on_poll(p)
        if self.tray:
            self.tray.update(p)

    def _on_connection(self, ok, detail):
        self.connection = (ok, detail)
        if not ok:
            self.state = None
            self.last_poll = None
        if self.window:
            self.window.on_connection(ok, detail)
        if self.tray and not ok:
            self.tray.disconnected(detail)

    def _on_busy(self, busy):
        if self.window:
            self.window.on_busy(busy)

    def _on_error(self, text):
        if self.window:
            self.window.on_error(text)
        else:
            print(text, file=sys.stderr)


def main():
    GLib.set_prgname("astro-cc")
    GLib.set_application_name("ASTRO A50")
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
