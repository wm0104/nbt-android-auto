# Legacy MOST 4.2 CarPlay B8 dynamic volume-to-zero (`vol1`)

On older MOST 4.2 NBT head units without main source `0xF6`, CarPlay audio runs
over interrupt channel `0xB8` (`input_stereo_3`). BMW `AudioProcess` enforces a
non-zero minimum volume floor on interrupt sources, so turning the volume knob
or steering-wheel `-` down all the way still leaves audible music.

This opt-in companion fixes that purely over USB (no AUX cable required), and
affects **only** CarPlay audio while `state=running && phone=1 && kind=carplay && source=00b8`:

1. `scripts/patch_carplay_dyn_gain.py`: version-locked, equal-size ELF patch for
   `v2026.12.04.13-fbab094a` `nbt_carplay`. Inside `mix_main()`, reads 1 byte
   (`atten`, `0..255`) from `g_cs->reserved[0]` (`/dev/shmem/nbt-cp-call` + 24):
   - `0` (or `g_cs == NULL`): exact 100% original audio bypass
   - `1..254`: stereo PCM scaled by `(255 - atten) / 256`
   - `255`: exact `0` digital silence
2. `scripts/build_vol_watch.py`: version-locked, RAM-isolated MOST observer
   derived from `nbt_knob` (`47` `/fs/ram3/nbt-` paths redirected to `/fs/ram3/vol-`),
   subscribing to center-console volume knob `3002 15/0C fkt=C01` (`SetFunction 0x01`
   on connect, `ClearAll 0x02` on exit) while passively observing steering-wheel
   `15/02 fkt=401`.
3. `scripts/nbt-aa-vol-owner.sh`: QNX-compatible POSIX shell companion launched by
   `boot.sh` when `LEGACY_AUDIO=1` (disable anytime via `touch $P/vol-owner.off`).
   Uses a car-tuned 30-step gentle curve (`$P/vol-curve` overrides without re-patching),
   discrete detent stepping for `15/0C C01`, edge + 450/85 ms hold-repeat for `15/02 401`,
   and QNX `print -n` + `dd bs=1 seek=24 count=1 conv=notrunc` preserving the 32832-byte
   shared-memory segment. Unplugging, switching to any stock audio source, or starting a
   new CarPlay session immediately resets `atten=0`.
