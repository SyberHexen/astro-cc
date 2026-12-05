# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""Command line entry point: GUI/tray by default, plus diagnostic modes."""

import os
import sys
import time

from . import __version__

USAGE = f"""astro-cc {__version__} - settings for the ASTRO A50 Gen 4

usage: astro-cc [--tray]        settings window (and tray icon if enabled)
       astro-cc --tray          start in the tray only
       astro-cc --dump          print everything the base station reports
       astro-cc --watch [SECS]  print live mix / EQ / battery changes (default 40 s)
       astro-cc --sniff [SECS]  passively print reports the base sends on its own (default 30 s)
       astro-cc --led-test      blink the base LED brightness between min and max
       astro-cc --version"""


def _dump():
    from . import a50
    a50.dump(a50.A50())


def _watch(secs):
    from . import a50
    dev = a50.A50()
    print(f"Watching for {secs} s; press the headset's game/voice balance buttons. Ctrl+C stops.")
    last = None
    end = time.monotonic() + secs
    while time.monotonic() < end:
        st = dev.status()
        cur = (dev.mix(), dev.balance(), dev.eq_preset() + 1, st.on, st.docked, dev.battery())
        if cur != last:
            mix, bal, eq, on, docked, (pct, chg) = cur
            print(f"{time.strftime('%H:%M:%S')}  mix {mix:3d}  default {bal:3d}  EQ {eq}  "
                  f"on={on} docked={docked}  battery {pct}%{' charging' if chg else ''}", flush=True)
            last = cur
        time.sleep(0.3)


def _sniff(secs):
    # Passive: send nothing, print every input report the base sends on its own.
    import fcntl
    import select
    from .a50 import MIMAS_PIDS
    from .transport import find_devices
    devs = find_devices(MIMAS_PIDS)
    if not devs:
        sys.exit("no ASTRO A50 found")
    path = devs[0][0]
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("astro-cc (tray) is running; quit it first so its polls don't show up here")
    print(f"Listening on {path} for {secs} s without sending anything. "
          "Turn the volume wheel, press buttons, dock/undock.", flush=True)
    end = time.monotonic() + secs
    n = 0
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            rep = os.read(fd, 64)
            n += 1
            print(f"{time.strftime('%H:%M:%S')}  {rep[:24].hex(' ')}", flush=True)
    print(f"{n} unsolicited report(s)")


def _led_test():
    from . import a50
    dev = a50.A50()
    orig = dev.brightness()
    print(f"LED brightness now {orig}. Watch the base station: alternating 20 / 70 every 3 s.")
    try:
        for _ in range(5):
            for v in (a50.BRIGHTNESS_MIN, a50.BRIGHTNESS_MAX):
                dev.set_brightness(v)
                print(f"  {'min' if v == a50.BRIGHTNESS_MIN else 'MAX'} ({v}), read back {dev.brightness()}")
                time.sleep(3)
    finally:
        dev.set_brightness(orig)
        print(f"restored {orig}")


def _secs(argv, default):
    try:
        return int(argv[2]) if len(argv) > 2 else default
    except ValueError:
        sys.exit(USAGE)


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    cmd = argv[1] if len(argv) > 1 else None
    if cmd in ("-h", "--help"):
        print(USAGE)
        return 0
    if cmd == "--version":
        print(__version__)
        return 0
    if cmd == "--dump":
        _dump()
        return 0
    if cmd == "--watch":
        _watch(_secs(argv, 40))
        return 0
    if cmd == "--sniff":
        _sniff(_secs(argv, 30))
        return 0
    if cmd == "--led-test":
        _led_test()
        return 0
    if cmd not in (None, "--tray"):
        print(USAGE, file=sys.stderr)
        return 2
    from .app import main as app_main
    return app_main()


if __name__ == "__main__":
    sys.exit(main())
