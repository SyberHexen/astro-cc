# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""Background thread that owns the device.

The UI never talks to hidraw directly: reads and writes are queued here and
results come back on the GTK main loop through GLib.idle_add. Writes are
coalesced per key so dragging a slider sends only the last value (the base
station takes ~3 s to acknowledge each setter).
"""

import collections
import threading
import time
import traceback

from gi.repository import GLib

from . import a50
from .transport import AstroError, DeviceBusy, DeviceGone

RELOAD_AFTER = {"save", "revert"}

POLL_INTERVAL = 5.0  # window open
RECONNECT_INTERVAL = 2.0


class Worker(threading.Thread):
    def __init__(self, on_state, on_poll, on_connection, on_busy, on_error):
        super().__init__(daemon=True)
        self.on_state = on_state
        self.on_poll = on_poll
        self.on_connection = on_connection
        self.on_busy = on_busy
        self.on_error = on_error
        self.cv = threading.Condition()
        self.writes = collections.OrderedDict()  # key -> (fn, args)
        self.reload_requested = True
        self.stop_requested = False
        self.dev = None
        self.poll_interval = POLL_INTERVAL
        self.poll_now = False

    # ---- called from the GTK thread -----------------------------------
    def submit(self, key, fn_name, *args):
        with self.cv:
            self.writes.pop(key, None)
            self.writes[key] = (fn_name, args)
            self.cv.notify()

    def reload(self):
        with self.cv:
            self.reload_requested = True
            self.cv.notify()

    def set_poll_interval(self, seconds):
        with self.cv:
            self.poll_interval = seconds
            self.poll_now = True
            self.cv.notify()

    def stop(self):
        with self.cv:
            self.stop_requested = True
            self.cv.notify()

    # ---- thread -------------------------------------------------------
    def _emit(self, cb, *args):
        GLib.idle_add(lambda: (cb(*args), False)[1])

    def _connect(self):
        try:
            self.dev = a50.A50()
        except (FileNotFoundError, OSError, DeviceBusy) as e:
            self.dev = None
            return str(e)
        return None

    def _disconnect(self, why):
        if self.dev:
            try:
                self.dev.close()
            except OSError:
                pass
        self.dev = None
        self._emit(self.on_connection, False, why)

    def _read_all(self):
        d = self.dev
        return {
            "info": d.info(),
            "status": d.status(),
            "radio_minor": d.base_fw_minor(),
            "headset_fw": d.headset_fw(),
            "battery": d.battery(),
            "mix": d.mix(),
            "eq_current": d.eq_preset(),
            "live": d.settings(a50.LIVE),
            "saved": d.settings(a50.SAVED),
        }

    def _poll(self):
        d = self.dev
        return {"status": d.status(), "battery": d.battery(), "mix": d.mix(),
                "eq_current": d.eq_preset()}

    def run(self):
        next_poll = 0.0
        while True:
            with self.cv:
                if self.stop_requested:
                    break
            if self.dev is None:
                err = self._connect()
                if self.dev is None:
                    self._emit(self.on_connection, False, err)
                    with self.cv:
                        self.cv.wait(RECONNECT_INTERVAL)
                    continue
                self._emit(self.on_connection, True, self.dev.path)
                self.reload_requested = True
            try:
                with self.cv:
                    job = self.writes.popitem(last=False) if self.writes else None
                    reload = self.reload_requested and not job
                    if reload:
                        self.reload_requested = False
                if job:
                    key, (fn_name, args) = job
                    self._emit(self.on_busy, True)
                    try:
                        getattr(self.dev, fn_name)(*args)
                        if key in RELOAD_AFTER:
                            with self.cv:
                                self.reload_requested = True
                    except DeviceGone:
                        raise
                    except AstroError as e:
                        self._emit(self.on_error, f"{key}: {e}")
                    finally:
                        with self.cv:
                            pending = bool(self.writes)
                        if not pending:
                            self._emit(self.on_busy, False)
                    continue
                if reload:
                    self._emit(self.on_busy, True)
                    st = self._read_all()
                    self._emit(self.on_state, st)
                    self._emit(self.on_busy, False)
                    next_poll = time.monotonic() + self.poll_interval
                    continue
                now = time.monotonic()
                with self.cv:
                    if self.poll_now:
                        self.poll_now = False
                        next_poll = now
                if now >= next_poll:
                    self._emit(self.on_poll, self._poll())
                    next_poll = now + self.poll_interval
                with self.cv:
                    if not (self.writes or self.reload_requested or self.stop_requested or self.poll_now):
                        self.cv.wait(max(0.05, next_poll - time.monotonic()))
            except DeviceGone as e:
                self._disconnect(str(e))
            except AstroError as e:
                self._emit(self.on_error, str(e))
                with self.cv:
                    self.cv.wait(1.0)
            except Exception:
                self._emit(self.on_error, traceback.format_exc())
                with self.cv:
                    self.cv.wait(1.0)
        if self.dev:
            self.dev.close()
