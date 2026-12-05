# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""ASTRO A50 Gen 4 (Mimas, PIDs 0x2a / 0x2c) command set.

Reverse-engineered from ASTRO Command Center (Win32/Qt, 2021, class AstroA50Mimas*) and
cross-checked with demoriaan/astro-a50-control docs/PROTOCOL.md (MIT), which was verified
on the same base station / firmware (9886:002c, 40372).

Every setting has a live and a saved copy. Setters change the live copy; CMD_SAVE (0x61)
stores everything on the headset. Getters take [0] = live / [1] = saved where supported.
"""

import struct
import time
from dataclasses import dataclass, field

from .transport import CommandError, Transport, find_devices

MIMAS_PIDS = (0x2A, 0x2C)

# Final published firmware (mimas_220420021220_tm-40372_tr-43_rm-39964_rr-43.afw)
LATEST_TX = 40372
LATEST_RX = 39964

LIVE, SAVED = 0, 1

EQ_PRESETS = 3
EQ_BANDS = 5
EQ_GAIN_MIN, EQ_GAIN_MAX = -12, 12
EQ_GAIN_OFFSET = 12
EQ_FREQ_MIN, EQ_FREQ_MAX = 80, 15000
EQ_BW_MIN, EQ_BW_MAX = 0.1, 3.0
EQ_BW_BANDS = (1, 2, 3)  # 0-based bands with a bandwidth (bands 1 and 5 are shelves)
EQ_BW_SCALE = 4096.0  # Q12 fixed point
EQ_NAME_MAX = 49

BRIGHTNESS_MIN, BRIGHTNESS_MAX = 20, 70
BRIGHTNESS_LEDS = 9
POWER_OFF_TIMES = (10, 15, 20, 25, 30)  # minutes

# Slider IDs for 0x68 (get) / 0x62 (set)
SLIDER_STREAM_MIC = 0
SLIDER_STREAM_CHAT = 1
SLIDER_STREAM_GAME = 2
SLIDER_STREAM_AUX = 3
SLIDER_MIC_LEVEL = 4
SLIDER_SIDETONE = 5
STREAM_CHANNELS = {
    SLIDER_STREAM_GAME: "Game",
    SLIDER_STREAM_CHAT: "Chat",
    SLIDER_STREAM_MIC: "Microphone",
    SLIDER_STREAM_AUX: "Aux",
}

NOISE_GATES = ("Streaming", "Night", "Home", "Tournament")  # raw values 0..3
MIC_EQS = ("Bright", "Airy", "Warm")  # raw values 0..2

WRITE_TIMEOUT = 6.0
RELAY_TIMEOUT = 6.0

CMD_INFO = 0x03
CMD_STATUS = 0x54
CMD_BASE_FW_MINOR = 0x55
CMD_SAVE = 0x61
CMD_SET_SLIDER = 0x62
CMD_SET_EQ_GAINS = 0x63
CMD_SET_NOISEGATE = 0x64
CMD_SET_EQ_PRESET = 0x67
CMD_GET_SLIDER = 0x68
CMD_GET_EQ_GAINS = 0x69
CMD_GET_NOISEGATE = 0x6A
CMD_GET_EQ_PRESET = 0x6C
CMD_SET_EQ_NAME = 0x6D
CMD_GET_EQ_NAME = 0x6E
CMD_SET_EQ_BAND = 0x6F
CMD_GET_EQ_BAND = 0x70
CMD_SET_MIC_EQ = 0x71
CMD_GET_MIX = 0x72
CMD_SET_BALANCE = 0x73
CMD_SET_POWER_OFF = 0x74
CMD_SET_BRIGHTNESS = 0x75
CMD_SET_ALERT = 0x76
CMD_GET_BALANCE = 0x77
CMD_GET_POWER_OFF = 0x78
CMD_GET_BRIGHTNESS = 0x79
CMD_GET_ALERT = 0x7A
CMD_GET_MIC_EQ = 0x7B
CMD_GET_BATTERY = 0x7C
CMD_HS_FW_MINOR = 0xD6  # relayed to the headset
CMD_HS_FW_MAJOR = 0xDA  # relayed to the headset


@dataclass
class EqBand:
    freq: int
    bandwidth: float  # 0 for shelf bands


@dataclass
class EqPreset:
    index: int  # 0-based
    name: str
    gains: list = field(default_factory=list)
    bands: list = field(default_factory=list)


@dataclass
class DeviceInfo:
    vid: int
    pid: int
    fw_date: str
    fw_version: int
    raw: bytes


@dataclass
class Status:
    docked: bool
    on: bool


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class A50:
    def __init__(self, path=None):
        if path is None:
            devs = find_devices(MIMAS_PIDS)
            if not devs:
                raise FileNotFoundError("no ASTRO A50 found")
            path = devs[0][0]
        self.path = path
        self.t = Transport(path)

    def close(self):
        self.t.close()

    def req(self, cmd, payload=b""):
        return self.t.request(cmd, payload)

    def write(self, cmd, payload=b""):
        """Setter: replies can take seconds while the base talks to the headset."""
        return self.t.request(cmd, payload, retries=0, timeout=WRITE_TIMEOUT)

    def _byte(self, cmd, payload=b""):
        return self.req(cmd, payload)[0]

    # ---- status / info ---------------------------------------------------
    def status(self):
        b = self._byte(CMD_STATUS)
        return Status(docked=bool(b & 0x01), on=bool(b & 0x02))

    def info(self):
        d = self.req(CMD_INFO)
        vid, pid = struct.unpack_from("<HH", d, 4)
        y, mo, da, h, mi, s = struct.unpack_from("<HBBBBB", d, 8)
        (fw,) = struct.unpack_from("<I", d, 0x15)
        return DeviceInfo(vid, pid, f"{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{s:02d}", fw, d)

    def base_fw_minor(self):
        """0x55 (radio/DSP version, e.g. 43). HID_ERROR_AVNERA_ERROR -> None: the base lost contact
        with its radio chip; relayed commands then fail and battery/mix freeze until the base is
        power-cycled."""
        try:
            return self._byte(CMD_BASE_FW_MINOR)
        except CommandError:
            return None

    def headset_fw(self):
        """(major, minor) via relayed commands, or None if the headset is unreachable."""
        try:
            major = struct.unpack_from("<I", self.t.request(CMD_HS_FW_MAJOR, retries=0,
                                                             timeout=RELAY_TIMEOUT).ljust(4, b"\0"))[0]
            minor = self.t.request(CMD_HS_FW_MINOR, retries=0, timeout=RELAY_TIMEOUT)[0]
        except CommandError:
            return None
        return major, minor

    def battery(self):
        """(percent, charging)"""
        b = self._byte(CMD_GET_BATTERY)
        return _clamp(b & 0x7F, 0, 100), bool(b & 0x80)

    def mix(self):
        """Live game/voice mix 0..255 (0 = all voice/chat, 255 = all game)."""
        return self._byte(CMD_GET_MIX)

    def save(self, attempts=3):
        """Store all live settings on the headset (0x61). Code 2 = busy, retry after 1.5 s."""
        for _ in range(attempts):
            d = self.write(CMD_SAVE)
            code = d[1] if len(d) > 1 else 0
            if code != 2:
                return code
            time.sleep(1.5)
        return code

    # ---- EQ ----------------------------------------------------------------
    def eq_preset(self):
        return _clamp(self._byte(CMD_GET_EQ_PRESET), 1, EQ_PRESETS) - 1

    def set_eq_preset(self, idx):
        self.write(CMD_SET_EQ_PRESET, [idx + 1])

    def eq_gains(self, idx, copy=LIVE):
        d = self.req(CMD_GET_EQ_GAINS, [idx + 1])
        off = 2 + copy * EQ_BANDS
        return [b - EQ_GAIN_OFFSET for b in d[off : off + EQ_BANDS]]

    def set_eq_gains(self, idx, gains):
        g = [_clamp(int(round(x)), EQ_GAIN_MIN, EQ_GAIN_MAX) + EQ_GAIN_OFFSET for x in gains]
        self.write(CMD_SET_EQ_GAINS, [idx + 1] + g)

    def eq_band(self, idx, band, copy=LIVE):
        d = self.req(CMD_GET_EQ_BAND, [idx + 1, band + 1])
        bw_live, bw_saved, f_live, f_saved = struct.unpack_from("<4H", d, 3)
        bw, f = (bw_live, f_live) if copy == LIVE else (bw_saved, f_saved)
        return EqBand(f, round(bw / EQ_BW_SCALE, 2))

    def set_eq_band(self, idx, band, freq, bandwidth):
        freq = _clamp(int(freq), EQ_FREQ_MIN, EQ_FREQ_MAX)
        if band in EQ_BW_BANDS:
            bw = int(round(_clamp(bandwidth, EQ_BW_MIN, EQ_BW_MAX) * EQ_BW_SCALE))
        else:
            bw = 0
        self.write(CMD_SET_EQ_BAND, struct.pack("<BBHH", idx + 1, band + 1, bw, freq))

    def eq_name(self, idx, copy=LIVE):
        d = self.req(CMD_GET_EQ_NAME, [idx + 1, copy])
        return d[2:].split(b"\0", 1)[0].decode("utf-8", "replace")

    def set_eq_name(self, idx, name):
        raw = name.encode("ascii", "replace")[:EQ_NAME_MAX]
        self.write(CMD_SET_EQ_NAME, bytes([idx + 1, len(raw) + 1]) + raw + b"\0")

    def eq_preset_full(self, idx, copy=LIVE):
        return EqPreset(
            idx,
            self.eq_name(idx, copy),
            self.eq_gains(idx, copy),
            [self.eq_band(idx, b, copy) for b in range(EQ_BANDS)],
        )

    # ---- sliders -------------------------------------------------------------
    def slider(self, sid, copy=LIVE):
        return self.req(CMD_GET_SLIDER, [sid])[2 + copy]

    def set_slider(self, sid, value):
        self.write(CMD_SET_SLIDER, [sid, _clamp(int(value), 0, 100)])

    # ---- microphone ----------------------------------------------------------
    def noise_gate(self, copy=LIVE):
        d = self.req(CMD_GET_NOISEGATE)
        return _clamp(d[1 + copy], 0, len(NOISE_GATES) - 1)

    def set_noise_gate(self, v):
        self.write(CMD_SET_NOISEGATE, [v])

    def mic_eq(self, copy=LIVE):
        return _clamp(self._byte(CMD_GET_MIC_EQ, [copy]), 0, len(MIC_EQS) - 1)

    def set_mic_eq(self, v):
        self.write(CMD_SET_MIC_EQ, [v])

    # ---- base station / headset settings ------------------------------------
    def balance(self, copy=LIVE):
        """Default balance 0..255 (0 = all voice/chat, 255 = all game)."""
        return self._byte(CMD_GET_BALANCE, [copy])

    def set_balance(self, v):
        self.write(CMD_SET_BALANCE, [_clamp(int(v), 0, 255)])

    def alert_volume(self, copy=LIVE):
        return _clamp(self._byte(CMD_GET_ALERT, [copy]), 0, 100)

    def set_alert_volume(self, v):
        self.write(CMD_SET_ALERT, [_clamp(int(v), 0, 100)])

    def brightness(self, copy=LIVE):
        d = self.req(CMD_GET_BRIGHTNESS, [copy])
        return _clamp(sum(d) // max(1, len(d)), BRIGHTNESS_MIN, BRIGHTNESS_MAX)

    def set_brightness(self, v):
        """Accepted and read back, but no visible effect on the base LEDs (tested docked and
        undocked, 20 vs 70). Not exposed in the UI; kept so revert restores the stored value."""
        v = _clamp(int(v), BRIGHTNESS_MIN, BRIGHTNESS_MAX)
        self.write(CMD_SET_BRIGHTNESS, [v] * BRIGHTNESS_LEDS)

    def power_off(self, copy=LIVE):
        v = self._byte(CMD_GET_POWER_OFF, [copy])
        return min(POWER_OFF_TIMES, key=lambda m: abs(m - v))

    def set_power_off(self, minutes):
        if minutes not in POWER_OFF_TIMES:
            raise ValueError(minutes)
        self.write(CMD_SET_POWER_OFF, [minutes])

    # ---- whole state ------------------------------------------------------------
    def settings(self, copy=LIVE):
        """All writable settings of one copy, as a dict usable by apply()."""
        return {
            "eq": [self.eq_preset_full(i, copy) for i in range(EQ_PRESETS)],
            "sliders": {s: self.slider(s, copy) for s in range(6)},
            "noise_gate": self.noise_gate(copy),
            "mic_eq": self.mic_eq(copy),
            "balance": self.balance(copy),
            "alert": self.alert_volume(copy),
            "brightness": self.brightness(copy),
            "power_off": self.power_off(copy),
        }

    def apply(self, target, current):
        """Write every value of `target` that differs from `current` (used for revert)."""
        for i, (t, c) in enumerate(zip(target["eq"], current["eq"])):
            if t.gains != c.gains:
                self.set_eq_gains(i, t.gains)
            for b, (tb, cb) in enumerate(zip(t.bands, c.bands)):
                if tb != cb:
                    self.set_eq_band(i, b, tb.freq, tb.bandwidth)
            if t.name != c.name and t.name:
                self.set_eq_name(i, t.name)
        for s, v in target["sliders"].items():
            if v != current["sliders"][s]:
                self.set_slider(s, v)
        for key, fn in (("noise_gate", self.set_noise_gate), ("mic_eq", self.set_mic_eq),
                        ("balance", self.set_balance), ("alert", self.set_alert_volume),
                        ("brightness", self.set_brightness), ("power_off", self.set_power_off)):
            if target[key] != current[key]:
                fn(target[key])


    def revert(self):
        """Write the saved copy back over the live one."""
        self.apply(self.settings(SAVED), self.settings(LIVE))


def dump(dev):
    info = dev.info()
    st = dev.status()
    radio = dev.base_fw_minor()
    print("base      ", f"PID 0x{info.pid:04x} fw {info.fw_version}.{radio if radio is not None else '?'}"
          f" build {info.fw_date}" + ("" if radio is not None else "  RADIO LINK STUCK - power-cycle the base"))
    print("headset   ", f"on={st.on} docked={st.docked}", "fw", dev.headset_fw())
    print("battery   ", dev.battery())
    print("live mix  ", dev.mix(), "(0 voice .. 255 game)")
    cur = dev.eq_preset()
    for copy, label in ((LIVE, "live"), (SAVED, "saved")):
        s = dev.settings(copy)
        print(f"--- {label} ---")
        for p in s["eq"]:
            mark = "*" if p.index == cur else " "
            bands = ", ".join(f"{b.freq}Hz/{b.bandwidth}" for b in p.bands)
            print(f"eq {mark}{p.index + 1} {p.name!r:10} {p.gains}  {bands}")
        for sid, name in STREAM_CHANNELS.items():
            print(f"stream {name:10}", s["sliders"][sid])
        print("mic level ", s["sliders"][SLIDER_MIC_LEVEL])
        print("sidetone  ", s["sliders"][SLIDER_SIDETONE])
        print("noise gate", NOISE_GATES[s["noise_gate"]])
        print("mic eq    ", MIC_EQS[s["mic_eq"]])
        print("balance   ", s["balance"])
        print("alert vol ", s["alert"])
        print("brightness", s["brightness"])
        print("power off ", s["power_off"], "min")
