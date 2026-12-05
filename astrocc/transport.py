# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""hidraw transport for ASTRO devices (vendor page 0xff32, report ID 2)."""

import errno
import fcntl
import glob
import os
import select
import threading
import time

ASTRO_VID = 0x9886
REPORT_ID = 0x02
REPORT_LEN = 64  # including report ID

STATUS_OK = 0x02
STATUS_EMPTY_OK = 0x00  # e.g. the brightness setter
STATUS_ERR = 0x01


class AstroError(Exception):
    pass


class DeviceGone(AstroError):
    pass


class DeviceBusy(AstroError):
    """Another program holds the base station (every hidraw reader sees every reply)."""


class CommandError(AstroError):
    def __init__(self, cmd, data):
        self.cmd = cmd
        self.data = data
        text = bytes(b for b in data if 32 <= b < 127).decode()
        super().__init__(f"command 0x{cmd:02x} failed: {data.hex(' ')} {text}")


def find_devices(pids=None):
    """Return a list of (hidraw path, vid, pid, name) for ASTRO vendor interfaces."""
    found = []
    for sys_dev in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(sys_dev, "device/uevent")) as f:
                ev = dict(l.strip().split("=", 1) for l in f if "=" in l)
            with open(os.path.join(sys_dev, "device/report_descriptor"), "rb") as f:
                desc = f.read()
        except OSError:
            continue
        hid_id = ev.get("HID_ID", "")
        try:
            _bus, vid, pid = (int(x, 16) for x in hid_id.split(":"))
        except ValueError:
            continue
        if vid != ASTRO_VID or (pids and pid not in pids):
            continue
        # vendor usage page 0xff32 (06 32 ff); skip other interfaces
        if not desc.startswith(b"\x06\x32\xff"):
            continue
        found.append(("/dev/" + os.path.basename(sys_dev), vid, pid, ev.get("HID_NAME", "")))
    return found


class Transport:
    """Request/response over hidraw.

    Request: 02 <cmd> <seq<<6 | len> payload
    Reply:   02 <status> <seq<<6 | len> data
    """

    def __init__(self, path, timeout=2.0):
        self.path = path
        self.timeout = timeout
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            self.fd = None
            raise DeviceBusy(f"{path} is in use by another program")
        self.seq = 0
        self.lock = threading.Lock()
        self.debug = bool(os.environ.get("ASTROCC_DEBUG"))

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _drain(self):
        while True:
            try:
                os.read(self.fd, REPORT_LEN)
            except BlockingIOError:
                return
            except OSError as e:
                if e.errno in (errno.ENODEV, errno.EIO):
                    raise DeviceGone(str(e))
                return

    def request(self, cmd, payload=b"", retries=1, timeout=None):
        """Send a command and return the reply payload (bytes after the length byte)."""
        for attempt in range(retries + 1):
            try:
                return self._request(cmd, payload, timeout or self.timeout)
            except (DeviceGone, CommandError):
                raise
            except AstroError:
                if attempt == retries:
                    raise

    def _request(self, cmd, payload, timeout):
        payload = bytes(payload)
        if cmd >= 0x80:
            payload = b"\x0a" + payload
        if len(payload) > 0x3f or len(payload) > REPORT_LEN - 3:
            raise ValueError("payload too long")
        with self.lock:
            if self.fd is None:
                raise DeviceGone("closed")
            seq = self.seq & 3
            self.seq = (self.seq + 1) & 3
            pkt = bytes([REPORT_ID, cmd, (seq << 6) | len(payload)]) + payload
            pkt = pkt.ljust(REPORT_LEN, b"\0")
            self._drain()
            try:
                os.write(self.fd, pkt)
            except OSError as e:
                raise DeviceGone(str(e))
            if self.debug:
                print(">>", pkt[: 3 + len(payload)].hex(" "))
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise AstroError(f"timeout waiting for reply to 0x{cmd:02x}")
                r, _, _ = select.select([self.fd], [], [], left)
                if not r:
                    continue
                try:
                    rep = os.read(self.fd, REPORT_LEN)
                except BlockingIOError:
                    continue
                except OSError as e:
                    raise DeviceGone(str(e))
                if len(rep) < 3 or rep[0] != REPORT_ID:
                    continue
                if (rep[2] >> 6) != seq:
                    # stale reply / unsolicited report
                    if self.debug:
                        print("<< (skip)", rep[:16].hex(" "))
                    continue
                n = rep[2] & 0x3f
                data = rep[3 : 3 + n]
                if self.debug:
                    print("<<", rep[: 3 + n].hex(" "))
                if rep[1] == STATUS_EMPTY_OK and n == 0:
                    return data
                if rep[1] != STATUS_OK:
                    raise CommandError(cmd, data)
                return data
