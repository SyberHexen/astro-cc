# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Andrew Hexen
"""App preferences (~/.config/astro-cc/settings.ini) and the login autostart entry."""

import os
import sys

from gi.repository import GLib

GROUP = "app"
DEFAULTS = {"tray": True, "notifications": True, "battery_low": 15, "battery_critical": 5,
            "tray_label": "both"}

AUTOSTART_NAME = "io.github.astrocc-tray.desktop"


def _config_dir():
    return os.path.join(GLib.get_user_config_dir(), "astro-cc")


def _path():
    return os.path.join(_config_dir(), "settings.ini")


class Config:
    def __init__(self):
        self.kf = GLib.KeyFile()
        try:
            self.kf.load_from_file(_path(), GLib.KeyFileFlags.KEEP_COMMENTS)
        except GLib.Error:
            pass

    def get(self, key):
        try:
            if isinstance(DEFAULTS[key], bool):
                return self.kf.get_boolean(GROUP, key)
            if isinstance(DEFAULTS[key], str):
                return self.kf.get_string(GROUP, key)
            return self.kf.get_integer(GROUP, key)
        except GLib.Error:
            return DEFAULTS[key]

    def set(self, key, value):
        if isinstance(DEFAULTS[key], bool):
            self.kf.set_boolean(GROUP, key, bool(value))
        elif isinstance(DEFAULTS[key], str):
            self.kf.set_string(GROUP, key, str(value))
        else:
            self.kf.set_integer(GROUP, key, int(value))
        os.makedirs(_config_dir(), exist_ok=True)
        self.kf.save_to_file(_path())


def _autostart_path():
    return os.path.join(GLib.get_user_config_dir(), "autostart", AUTOSTART_NAME)


def launcher_path():
    """The astro-cc launcher script this process was started from."""
    exe = os.path.realpath(sys.argv[0])
    if os.path.basename(exe) == "astro-cc":
        return exe
    return os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "astro-cc")


def autostart_enabled():
    return os.path.exists(_autostart_path())


def set_autostart(enabled):
    path = _autostart_path()
    if not enabled:
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=ASTRO A50 tray\n"
            "Comment=Headset battery in the tray\n"
            f"Exec={GLib.shell_quote(launcher_path())} --tray\n"
            "Icon=audio-headset\n"
            "Terminal=false\n"
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
