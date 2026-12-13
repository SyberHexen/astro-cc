# astro-cc

Linux settings app and tray (Python + GTK 3) for the ASTRO A50 Gen 4 base station
(USB `9886:002a` / `9886:002c`, "Mimas"). It talks to the base over hidraw.

- **Equalizer:** active preset, per-preset gains (-12…+12 dB), band frequencies, bandwidths
  of the three peaking bands, preset names
- **Microphone:** USB mic level, sidetone, noise gate (Streaming / Night / Home / Tournament),
  mic EQ
- **Stream port:** game / chat / mic / aux output mix
- **Device:** default game/voice balance, alert tone volume, auto power-off, battery and live
  mix, headset on/docked, base and headset firmware versions
- Changes apply immediately (live copy); **Save to headset** stores them, **Revert** restores
  the saved copy
- **Tray** (XApp status icon): battery and game/voice mix, quick EQ preset switch, low-battery
  notifications

Firmware updating is not implemented. The A50 Gen 5 (Logitech, `046d:0b1c`) uses a different
protocol and is not supported.

## Install

Packages for each version are on the [Releases](https://github.com/SyberHexen/astro-cc/releases)
page: a `.deb` (Debian, Ubuntu, Linux Mint), an Arch package and the Python wheel / source
tarball, with `SHA256SUMS`.

### Debian / Ubuntu / Linux Mint

    sudo apt install ./astro-cc_*_all.deb

apt pulls in the dependencies (PyGObject, GTK 3, XApp, libnotify). The package installs the
`astro-cc` command, the menu entry and the udev rule (`/usr/lib/udev/rules.d/60-astro-cc.rules`);
the audio examples go to `/usr/share/doc/astro-cc/examples/audio/`. Build it yourself from a
clone with `dpkg-buildpackage -us -uc -b` (needs `debhelper dh-python`).

### Arch Linux

    sudo pacman -U astro-cc-git-*.pkg.tar.zst

or build from a clone with the [`PKGBUILD`](packaging/arch/PKGBUILD):

    cd packaging/arch
    makepkg -si

It builds the git `HEAD` of the checkout and installs the `astro-cc` command, the menu entry,
the udev rule and the audio examples (`/usr/share/doc/astro-cc/audio/`).

### Other distributions

Install the runtime dependencies from your distribution: Python ≥ 3.10, PyGObject, GTK 3,
XApp (for the tray), libnotify, Pango and pycairo. Then install the app and its system files:

    pip install --user .                     # or: pipx install --system-site-packages .
    sudo install -Dm644 data/70-astro-a50.rules /usr/lib/udev/rules.d/70-astro-a50.rules
    sudo udevadm control --reload && sudo udevadm trigger
    install -Dm644 data/io.github.astrocc.desktop ~/.local/share/applications/io.github.astrocc.desktop

The udev rule gives the logged-in user access to the base station's hidraw node; without it
only root can open it. Replug the base station after installing the rule.

### From the source tree

    ./astro-cc

## Usage

    astro-cc                 # settings window (and tray icon if enabled)
    astro-cc --tray          # start in the tray only
    astro-cc --dump          # print everything the base station reports
    astro-cc --watch [SECS]  # print live mix / EQ / battery changes
    astro-cc --sniff [SECS]  # passively print reports the base sends on its own
    ASTROCC_DEBUG=1 astro-cc --dump   # with raw HID traffic

Only one program can talk to the base station at a time: every reader of the hidraw node sees
every reply, so astro-cc takes an exclusive lock. Close ASTRO Command Center (Wine) or other
A50 tools first. Running `astro-cc` again opens the window of the running instance.

The Device tab's **Application** section has switches for the tray icon, starting in the tray
at login (writes/removes `~/.config/autostart/io.github.astrocc-tray.desktop`), low-battery
notifications with adjustable low / critical levels (default 15 % / 5 %) and what the tray
shows: a battery/mix image (battery and % on top, `V ■■□□□ G` below), a mix gauge with
battery %, a battery icon with %, or the gauge alone. Settings are stored in
`~/.config/astro-cc/settings.ini`. With the tray enabled, closing the window only hides it.

The tray uses XApp.StatusIcon (Cinnamon/MATE/Xfce xapp applet; other panels through
xapp-sn-watcher). The base is polled every 2 s while only the tray is running and every
second while the window is open.

## Audio setup (PipeWire)

The A50 shows up as two outputs, **Game** and **Chat**, and the headset's balance buttons fade
between them; at full game the Chat output is silent, at full voice the Game output is. Desktop
audio should go to Game and voice apps to Chat. Stock PipeWire setups get this wrong in a few
ways, and [`data/audio/`](data/audio/) has optional user configs for each (installed by the
package to `/usr/share/doc/astro-cc/audio/`, never activated automatically):

| Problem | File | Copy to |
|---|---|---|
| Chat becomes the default output (WirePlumber ranks it 1100 vs 828 for Game and ignores the profile's `intended_roles = phone` hint) | `wireplumber.conf.d/51-astro-a50-game-default.conf` | `~/.config/wireplumber/wireplumber.conf.d/` |
| Voice apps play on the default (Game) output | `pipewire-pulse.conf.d/51-astro-a50-voice-chat.conf` (Discord, Vesktop, WebCord, Legcord, TeamSpeak, Mumble) | `~/.config/pipewire/pipewire-pulse.conf.d/` |
| Discord 2.0 (the Rust client) plays on the Game output: it talks to PipeWire directly, so the pipewire-pulse rule above doesn't reach it. Keep Discord's own Output Device on Game (Chat there makes others hear an echo) | `client.conf.d/51-astro-a50-discord-chat.conf` | `~/.config/pipewire/client.conf.d/` (then restart Discord) |
| Cinnamon's / GNOME's sound menu shows one "Headphones" entry for both outputs (they share one port), so it can only select one of them | `alsa-card-profile/mixer/` (profile set + two paths: own "Game" and "Chat" ports) | `~/.config/alsa-card-profile/mixer/` |

After copying, restart the audio services and pick **Astro A50 Game** as the output:

    systemctl --user restart pipewire pipewire-pulse wireplumber

The `alsa-card-profile` override replaces PipeWire's `usb-gaming-headset.conf` for your user,
so it also affects other headsets that use that profile (SteelSeries Arctis 7/Pro, LucidSound
LS31), and PipeWire updates to that file don't reach you while it exists.

## Notes

- Setters are relayed to the headset and take up to ~3 s to be acknowledged. The app queues
  them and only sends the latest value per control.
- Balance and mix: 0 = all voice/chat, 255 = all game.
- If headset settings stop applying, battery/mix stop updating and the app warns that the base
  cannot talk to its radio chip, unplug the base station completely for 10 s.
- The headset's volume wheel and mic mute are not reported to the PC.
- Base LED brightness (0x75/0x79) is stored by the base but has no visible effect on this
  hardware, so the app doesn't show it; `astro-cc --led-test` repeats the test.

## Releasing

1. Set the version in `astrocc/__init__.py` and add a `debian/changelog` entry with the same
   version (`dch -v X.Y.Z-1`).
2. Commit, then tag and push: `git tag -a vX.Y.Z -m "astro-cc X.Y.Z" && git push origin vX.Y.Z`.

The [Release workflow](.github/workflows/release.yml) checks that the tag matches both versions,
builds the wheel / sdist, the `.deb` (Ubuntu 24.04) and the Arch package, and publishes them
with `SHA256SUMS` as a GitHub release. Running the workflow by hand only builds the packages.

## Credits

- HID protocol reverse-engineered from ASTRO Command Center 2021 (Win32/Qt) and cross-checked
  with the hardware-verified notes of
  [demoriaan/astro-a50-control](https://github.com/demoriaan/astro-a50-control) (MIT): slider
  IDs, noise gate / mic EQ values, live/saved copies, status bits, headset firmware commands.
- The `alsa-card-profile` files in `data/audio/` are modified copies of PulseAudio's /
  PipeWire's `usb-gaming-headset` profile files (LGPL-2.1-or-later, headers kept).

## License

Copyright (C) 2026 Andrew Hexen

astro-cc is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version. See [LICENSE](LICENSE).

The files in `data/audio/alsa-card-profile/` are derived from PulseAudio / PipeWire and remain
under the GNU Lesser General Public License 2.1 or later (see their headers).

