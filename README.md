# astro-cc

Linux settings app (Python + GTK 3) for the ASTRO A50 Gen 4 base station
(USB `9886:002a` / `9886:002c`, "Mimas"). It talks to the base over hidraw using the
protocol reverse-engineered from ASTRO Command Center 2021 (Win32/Qt), cross-checked with the
hardware-verified notes of [demoriaan/astro-a50-control](https://github.com/demoriaan/astro-a50-control)
(MIT; slider IDs, noise gate / mic EQ values, live/saved copies, status bits, headset firmware).

- Equalizer: active preset, per-preset gains (-12…+12 dB), band frequencies,
  bandwidths of the three peaking bands, preset names
- Microphone: mic level, sidetone, noise gate (Streaming / Night / Home / Tournament), mic EQ
- Stream port: game / chat / mic / aux output mix
- Device: default game/voice balance, alert tone volume, auto power-off,
  battery and live mix, headset on/docked, base and headset firmware versions
- Changes apply immediately (live copy); **Save to headset** stores them, **Revert** restores
  the saved copy

Firmware updating is not implemented.

## Run

    ./astro-cc            # GUI (opens the window of the running instance if there is one)
    ./astro-cc --tray     # tray: game/voice mix gauge + battery %, quick EQ switch, low-battery alerts
    ./astro-cc --dump     # print everything the base reports
    ./astro-cc --watch    # print live mix / EQ / battery changes for 40 s
    ASTROCC_DEBUG=1 ./astro-cc --dump   # with raw HID traffic

Needs `python-gobject` and GTK 3. Your user needs read/write access to the base station's
hidraw node; `data/70-astro-a50.rules` grants it to the logged-in user (`uaccess`).

The Device tab's **Application** section has switches for the tray icon, starting in the tray
at login (writes/removes `~/.config/autostart/io.github.astrocc-tray.desktop`) and low-battery
notifications with adjustable low / critical levels (default 15 % / 5 %); they are stored in `~/.config/astro-cc/settings.ini`. With the tray enabled, plain
`./astro-cc` also starts it.
The tray icon is a small gauge whose needle leans left (voice) or right (game); its symbolic
icons are generated into `~/.local/share/icons/hicolor/scalable/status/astro-cc-mix-*`. "Tray
shows" switches between gauge + battery %, battery icon + %, or the gauge alone.
The tray uses XApp.StatusIcon (Cinnamon/MATE/Xfce xapp applet; other panels through
xapp-sn-watcher). With the tray running, closing the window only hides it. The base is polled
every 30 s while only the tray is visible and every second while the window is open.

## Notes

- Setters are relayed to the headset and take about 3 s to be acknowledged. The app queues
  them and only sends the latest value per control.
- The app takes an exclusive lock on the hidraw node: every reader of the node sees every
  reply, so close ASTRO Command Center / other A50 tools first.
- Balance and mix: 0 = all voice/chat, 255 = all game.
- Base LED brightness (0x75/0x79) is stored by the base but has no visible effect on this
  hardware (blink test docked and undocked), so the app doesn't show it. `./astro-cc --led-test`
  repeats the test.
