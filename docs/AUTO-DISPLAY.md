# CarPlay display on connection

This opt-in companion is for the verified wired-iPhone NBT installation. Put
`connect` in `display-profile` and install `display-owner.sh` beside boot.sh.
It reuses the published plugin's `/fs/ram3/nbt-aa-show` interface; it does not
request the iPhone home screen, PLAY, or change audio/steering controls.

Connection requires the private native PID to be alive with a fresh heartbeat,
matching public/private sessions, kind=carplay, and the current AirPlay RECORD.
The original decoder cold-boot guard remains: nbt_knob writes fav-done only
after its showdelay (default 40 seconds). This profile disables its old
once-per-boot automatic show and lets the companion handle real connections.
Consequently this opt-in profile is not a validated Android Auto auto-display
configuration; Android support is outside the present vehicle acceptance.

The companion requests foreground at most three times and confirms focus with
the plugin's hold-focus log plus the hidden flag. A consumed show file alone
is not success. A driver's leave log/immediate fresh leave marker suppresses
future requests for the connection; the RAM journal preserves that choice
through controller or native-service restarts. A protocol-session change or
waiting_for_hmi is not treated as a physical unplug.

Only explicit waiting_for_phone/phone=0 ends a connection. An unplug cancels
queued auto-display. If returning from CarPlay, fullscreen is released before
a MENU request through the existing MOST writer. PDC/unknown parking state
defers these actions, and any newly present USB phone cancels the old MENU
without waiting for the new RECORD. Automatic return does not create a driver
leave marker. PDC must report the complete JSON integer 2 before auto-show or
automatic return is allowed.

Launch with QNX `on -d -s sh display-owner.sh --run`. The atomic RAM lock is
not automatically reclaimed; a manual deployment must check its PID and
program path before removing a stale lock. Logs/phase state are RAM-only.

`python scripts/test_auto_display.py` exercises the real shell state machine
against NBT-style status/log/flag files. Actual HMI/MOST timing, the cold boot
and PDC return still require car tests. The first live manual show probe only
proved that the interface works; it was not automatic-entry acceptance.
