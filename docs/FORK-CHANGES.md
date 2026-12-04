# Changes in this fork

This fork ([valinet/nbt-android-auto](https://github.com/valinet/nbt-android-auto)) builds on upstream
[JayJay3071/nbt-android-auto](https://github.com/JayJay3071/nbt-android-auto) `main` at `12c8411` (2026-11-11). It was
developed and tested on a BMW F30 with NBT. Reverted experiments are not listed; only what the code does now.

**Setup:** a dedicated phone that always stays in the car, connected via USB. Its sound comes over USB into the car
(source `f6`, see Audio below); the 3.5 mm cable to AUX is optional (flag file `media-jack` = the old cable setup).

**Split screen:** I primarily develop and test this with iDrive's split screen on, showing the trip computer. Other
split screen contents, or split screen off, get less testing.

Most behaviour has an off switch: an environment variable read by `nbt_knob`, or a flag file in
`/var/opt/hmi/data/rw/NbtAndroidAutoRT`. Defaults are as described. Commands for building and debugging:
[WORKFLOW.md](WORKFLOW.md).

## Android Auto page (HMI plugin)

The plugin starts with iDrive, can bring Android Auto to the front from anywhere, and holds the picture on one screen.

| Change | What it does |
| --- | --- |
| Menu | Picture mode buttons renamed "Split screen" / "Full width", hint lines removed; mode change works right after boot |
| Restart system | On the Android Auto page: reboots the head unit with `nbt_reset` (UDS 11 01 through the gateway); the separate NbtReboot plugin is gone. From a laptop: `scripts/nbt_reset.py`, or `nbt_aa_installer.py --cli reboot` / `build_all.py --install` (the same `nbt_reset` on the head unit). `shutdown -S reboot` (2026-11-29) crashed the HMI instead of rebooting (car 2026-11-30), so this is back |
| Start at boot | Replaced by "Connect automatically" (2026-11-27, file `gate-on` when unticked): ticked, the phone is taken when plugged in and the first session of a boot comes to the front |
| App opened at boot | With the TerminalUI hold page in the app, iDrive takes our focus events only once one of our pages has been opened since the HMI start (2026-11-28: start at boot and long BACK did nothing after a boot; fine with the hold page a plain page). Until then a show request first performs actionEvent 785 on a combinedAction (raAction 728 + hmiAction to the main page 13, as if the entry had been chosen; HmiMain3D refuses an actionEvent on a plain hmiAction; to page 10 until 2026-12-04, which then held from there) |
| Service start | The Android Auto service starts at once, no 15 s delay; no HMI gate (opt-in file `gate-on`) |
| Menu entry | Under ConnectedDrive (`applicationType="OnlineServices"`, since 2026-12-04; under Multimedia before, see Parking assistant); opens the main page 13 directly (see iDrive pages below) |
| Early start | The plugin calls `PluginApp::start()` itself when iDrive loads it, so its timers run before the page is first opened |
| Show request | Any program creates `/fs/ram3/nbt-aa-show`; within 250 ms the plugin brings Android Auto to the front |
| Parking assistant | Reads iDrive car data `sensors.PDCStatus` (1 = on, 2 = off). While it is on, Android Auto's window is hidden and the hold page does not take the screen back. When it closes, iDrive returns to the application it saved when the parking screen opened ([PARKING-RETURN.md](PARKING-RETURN.md)): with the plugin as `applicationType="OnlineServices"` (since 2026-12-04) that is our app, on page 10, and when Android Auto / CarPlay was on screen before, the plugin goes on to the picture from there (page 10 getting the focus within 6 s of the off). Already back on the hold page: the picture again. Until 2026-12-04 (`Multimedia`: iDrive returns to the screen of the current audio source, ours has none) iDrive stayed on the parking assistant's inactive screen, and `nbt_knob` sent MENU, then the plugin held (until 2026-11-28 NAV). |
| Keys to iDrive | The plugin asks `nbt_knob` for MENU / BACK (`/fs/ram3/nbt-aa-hmi-key`: iDrive's call screens over Android Auto, BACK after iDrive's jump to its Telephone menu and on question pages). Such a key comes back to `nbt_knob` like the driver's: it is ours when it comes from our own MOST device, or within 1 s when it is the very key we sent (until 2026-12-04 any key within 1 s, which dropped a driver's NAV right after our BACK). A key, push or tilt counts only from the controller: the source and protocol of its knob turns (C10 turns, keys in C20; or C46 turns, keys in C47 / C4F); car 2026-12-04: a TEL key nobody pressed came 1-3 s after NAV over CarPlay, as iDrive opened its navigation. Every hard key's message is logged (`[Knob]   NAV down from E5/01 C20 ...`). The controller's keys go from 3002 to the HMI's address (2021 in this car); before the driver has pressed a controller key, `nbt_knob` takes that address from the controller's periodic `E5/0F C06`. iDrive drops the first controller message after its start and any with counter `ff`, so while the controller is silent one `ff` message goes first. |
| BACK fallback | If iDrive's BACK still leaves the page, one focus event brings Android Auto back (1 per s, 10 per minute) |
| Hold screen | One inert hold screen instead of 8 nested ones |
| Focus event limit | iDrive performs each focus event of an app at most 11 times per HMI start (HmiMain3D `CFocusEvent::perform`, "FocusEvent counter > 10"), which made it ignore the hold events until a reboot. The page XML has a pool of 500 focus events (200–699, all to the hold screen, about 5000 refocuses per boot); the plugin uses each 10 times, then the next |
| Night mode | This NBT has no day/night car data, so the headlights stand in: iDrive car data `controls.headlights` goes to `/fs/ram3/nbt-aa-headlights`; the session sends headlights on = night to the phone as Android Auto's night mode, so maps go dark at night |

## Controller and steering wheel (nbt_knob)

`nbt_knob` only listens on MOST, so iDrive always sees every key; the fixes steer iDrive with injected controller
messages instead of blocking keys. The controller tricks act only while a phone session runs and the picture is on
screen.

| Input | Behaviour now |
| --- | --- |
| Tilts | Go to the phone only: the hold state is iDrive's TerminalUI page in full screen (2026-11-28), which keeps them from iDrive (the earlier tilt right / BACK tricks sent to iDrive are gone) |
| BACK | Short press: the phone (sent on the release; without a session, on the main page in full screen, iDrive's as a long press). Held 700 ms (`NBT_BACK_LONG_MS`): iDrive's BACK; the picture hides, the page goes back to normal view and nbt_knob sends BACK to iDrive again |
| BACK held elsewhere | 700 ms: brings Android Auto / CarPlay to the front from any screen ("Hold BACK to show"; iDrive acts on BACK only on the release) |
| OPTION | Hides the picture; iDrive opens the hold page's option panel ("CarPlay" / "Android Auto") with "CarPlay Settings" / "Android Auto Settings" (plain "Settings" without a phone), which also has "Connect automatically" and "Listen to ..."; BACK there goes back to the picture |
| MENU | Hides the picture; the full screen page keeps MENU from iDrive, so the page goes back to normal view and nbt_knob sends MENU to iDrive again once the driver's MENU is released |
| COM, MEDIA, NAV | Hide the picture at once and stay with iDrive (NAV no longer brings Android Auto up, 2026-11-28: iDrive acts on the press, so a long NAV cannot be ours) |
| Wheel roller | Up = NEXT, down = PREVIOUS (2026-12-03, as the cluster's track list; the other way round 2026-11-28 to 12-03), push = PLAY_PAUSE on the release, only while the source is AUX (`NBT_WHEEL_AUX_ONLY`). With CarPlay a push shows the track list in the cluster (turns select, a push acts); a long push opens the cluster's overlay menu; the double push is gone (2026-12-03, [CLUSTER-LISTS.md](CLUSTER-LISTS.md)) |
| Roller at start | The first status after start (`ff`) is ignored; only `80` / `7e` count as steps (fixed a one-time song skip at boot) |
| Phone button | Roller and push stay with iDrive's contact list until 4 s without a turn (`NBT_LIST_HOLD_S`) |

## Audio source (MOST ConnectionMaster)

`nbt_knob` reads and switches the car's audio source directly, through the source master at MOST address 100E
(FBlock 03, the ConnectionMaster).

**Android Auto sound over USB (car-tested 2026-11-18):** the phone's media, navigation prompts and system sounds come
over the Android Auto connection and are written into io-amp input `input_stereo_1` (`aa_media_out`, A2I client,
48 kHz stereo, media turned down under prompts, acks once played). That input plays as main source **`f6`**, which the
amplifier builds without a medium; iDrive keeps it, shows a globe with a music note as the source and leaves the steering wheel to us. `f6` is the
Android Auto source: play or "Listen to ..." switches to it, leaving it pauses the phone, the rocker goes to the
phone only on `f6`. iDrive's AUX stays factory. The file `media-jack` in `/var/opt/hmi/data/rw/NbtAndroidAutoRT` brings
back the cable setup (no media channel, the Android Auto source is AUX, choosing AUX opens Android Auto). Prompts
while another source plays (radio, Bluetooth, AUX, none) go into `input_stereo_3` instead, and `nbt_knob` builds
connection **`b8`** (the browser, interrupting) for them: the main source is muted while the prompt plays, then `b8` is
removed 0.8 s after it (like traffic news). Flag file `prompts-off`: prompts only on Android Auto's source.
Both inputs are written in 4096-byte packages (21 ms, three queued) by writer threads at priority 21 (`NBT_A2I_PRIO`); the writer sleeps until a package is due instead of
polling every millisecond (1024-byte packages are the fallback; env `NBT_A2I_BUF`, `NBT_A2I_PACKAGES`).

**Car microphone (2026-11-20, not yet car-tested here):** when the phone opens the microphone (Google Assistant,
voice search; channel 14, already offered by the NBT-AAD service discovery), `aa_mic` captures from the car's audio
manager through the A2I client: endpoint `/output_multich_0`, 22050 Hz, 4 channels, 16-bit. Channels 0 and 1 are
averaged, interpolated to 16 kHz mono, amplified x4 (`NBT_MIC_GAIN` 1..16) and sent in 16 ms chunks until the phone
closes the microphone. No echo cancellation (the phone turns its own sound down while the Assistant listens).
`NBT_MIC=0` turns it off; `NBT_MIC_ENDPOINT` / `NBT_MIC_RATE` / `NBT_MIC_CHANNELS` select another endpoint. Each
capture ends with an `AA_MIC ... closed` line in the session log with the level (peak and RMS), so silence can be told
from speech. A long press (0.75 s or more) of the steering-wheel voice button starts the Assistant while Android Auto
is on screen (`nbt_knob`, NBT-AAD's code, sends the phone key 84 on release; `native_service` sets
`NBT_PTT_ASSISTANT=1`, `=0` leaves the button to iDrive). A short press stays with BMW's voice control.
From the phone's voice session start to its end (the session marks it with `/fs/ram3/nbt-aa-voice`, patch
`nbt-aad-aa_session-voice-session`), while another source plays (radio, Bluetooth, ...), `nbt_knob` builds connection
`b8` as for a prompt: that source is muted while the Assistant listens, thinks and answers, however long that takes.
A short press (BMW's voice control) while Android Auto's source plays and the phone plays pauses the phone; it plays
again when Android Auto's source, muted by the dialog (state `04` in the 100E table), plays again, or after 4 s if the
dialog never muted it. Leaving Android Auto's source in between drops the resume.
A call made or answered in iDrive (connection `090` in the 100E table, `093` presumably for a second phone) pauses the
phone if it plays on Android Auto's source; it plays again once the table has had no call connection (nor another
interrupting one) for 2 s, so ringing and picking up count as one call (`NBT_CALL_PAUSE=0` off).
With CarPlay, the iPhone's own calls are left to the iPhone (it pauses and resumes its music itself); only a call of
another phone on the car's telephone (no call reported by the iPhone 1.5 s after `090` / `093` came) pauses CarPlay
(explicit Pause 127, Play 126 afterwards). If the iPhone does not resume its music 2 s after its own call (the YouTube
app sometimes does not), `nbt_carplay` sends an explicit Play, once more 2 s later, when the music played as the call began.
iDrive's call screens: a call (connection `090`, `nbt_knob` marks it with `/fs/ram3/nbt-aa-call`) that starts while
Android Auto is on screen, or left it less than 3 s before, is over Android Auto until 6 s after it ends. Meanwhile our
page losing the focus for 1 s is one of iDrive's call screens; iDrive ignores our focus events while it is up, so
`nbt_knob` sends one NAV to iDrive (as the driver's NAV, which worked) and the show request follows (at most every
3 s). An iDrive key leaves iDrive on screen for the rest of the call.

| Function | How |
| --- | --- |
| Read the source | Notification registration at 100E (`03/00 fkt 001`); 100E answers at once and on every switch with `fkt C03`: `00 00`, then {id (2 bytes), state} per connection. The source is the first main-source entry (`f6` Android Auto, `bb` AUX, `c7` Bluetooth, `01` radio, ...); an empty table (CD/DVD without a disc) = none. A plain Get is refused |
| Switch the source | `03/00 fkt 053` (BuildHighSyncConnection) to 100E with {request number, connection}; `fkt 054` removes one |
| Leaving Android Auto's source | Sends PLAY_PAUSE (85) to the phone if it is playing (`NBT_AUX_PAUSE`); keys 126 / 127 are not used, they dropped the session |
| Back on it | Sends PLAY_PAUSE again if the pause was ours (`NBT_AUX_RESUME`) |
| Phone starts playing | Switches to Android Auto's source if it is not active (`NBT_PLAY_AUX`) |
| AUX chosen in iDrive | Cable setup only (`media-jack`): brings Android Auto to the front (`NBT_AUX_OPENS_AA`) |

`NBT_AUX_SOURCE` is Android Auto's source: `f6` by default, `bb` (AUX) with `media-jack`.

The phone's playing / paused state comes from the session: a small NBT-AAD core patch
(`patches/nbt-aad-aa_session-media-state.patch`) writes it to `/fs/ram3/nbt-aa-media` (2 = playing, 3 = paused).

## Connection, USB, service and decoder

- **Decoder audio bug:** `NmeCmdLine -a0` set `Audio/Enable=0` in io-nme's one global option set, so every source
  iDrive started afterwards (Bluetooth, AUX) had no audio until an HMI reboot. The decoder no longer passes `-a0`, and
  saves and restores the options it changes (`nme-options.saved`, cleared at boot).
- **Reconnect:** after each failed attempt the service resets the phone's USB connection; "Reconnect" is asked for
  only after 3 resets. Not when the device left by itself after the session (gone, normal mode or another address):
  a wireless Android Auto adapter does that while it connects the phone (2026-11-24, [WIRELESS.md](WIRELESS.md)).
- **Phone certificate:** any certificate from the phone is accepted, logged in the session log (2026-11-24: a
  wireless adapter sends one that expired in 2022).
- **Wireless CarPlay (2026-11-24):** a Radxa ZERO 3W on the USB port (1d6b:0104) starts `nbt_carplay --wireless`;
  the board relays the iPhone's Bluetooth iAP2 and bridges its access point to the NBT; sound over Wi-Fi as AAC-LC /
  Opus (FAAD2, libopus) ([WIRELESS-BRIDGE.md](WIRELESS-BRIDGE.md)).
- **Wireless CarPlay pause, next, previous:** while music plays, these keys drop the music already queued and what
  the iPhone still sends of the old track, so the change is heard when the key is pressed (wired unchanged).
- **Service log:** native_service writes to `/fs/ram3/nbt-aa-native/native.log` (before: nowhere), also in the
  installer's diagnostic zip.
- **Driving side (2026-12-03, not car-tested):** CarPlay's dock and Android Auto's rail go to the driver's side.
  native_service decides it before every session: `NBT_DRIVE_SIDE=left|right` in its environment, the package file
  `drive-side` (`left` / `right`), the car (`/fs/ram3/nbt-aa-drive-side-car`, nothing writes it yet: where the car keeps
  it is still to be found, [CAR_INPUTS.md](CAR_INPUTS.md#drive-side-source)), else left, logged as `[native] driving
  side`. It goes to nbt_carplay (`/info` `rightHandDrive`), to the Android Auto core (service discovery field 6, the
  driver's position, core patch `nbt-aad-sdr_builder-driver-position.patch`, `NBT_DRIVER_POSITION`; the session log
  says `[SDR] driver position`) and to `/fs/ram3/nbt-aa-drive-side` for nbt_decoder's overlays.
- **Service restarts:** `nbt_decoder` outlives them (its car stream works once per boot); when it has to be started
  again, iDrive's page asks for a system restart ([DECODER.md](DECODER.md)).
- **Bluetooth audio while Android Auto runs:** `accessory_window` covers the MTP module `iofs-pfs.so` instead of
  `io-fs-media`, which Bluetooth audio needs.
- **USB reads:** a session's USB read waits 8 s instead of 2 s (the session's own 5 s silence rule decides), and
  failed transfers are logged as `AA_USB_IN/OUT_FAILED`.
- **Phone keys:** the session lets the media keys 85, 87 and 88 through to the phone.
- **Hardware decoding (opt-in):** the flag file `/var/opt/hmi/data/rw/NbtAndroidAutoRT/hwdecode` makes the decoder use
  `NmeCmdLine -wd 1` instead of software decoding, from the next session on. Off by default: on 2026-11-10 it gave
  seconds of delay.

- **Video flow control:** the phone's video frames are acknowledged only once they are written to the decoder FIFO or
  dropped, so the phone stays at most its window of 10 frames ahead of the decoder instead of filling the queue
  (`patches/nbt-aad-aa_session-video-acks.patch`; a frame not taken within `NBT_AA_VIDEO_ACK_FORCE_MS`, default 1500, is
  acked anyway; `NBT_AA_VIDEO_ACKS=0` = ack on arrival as before).
- **Decoder mode (default):** `nbt_decoder` decodes the picture with FFmpeg 2.8 (H.264 only, with its SIMD assembly)
  and shows it through the car's own video library in iDrive's EARLYVIDEO window, instead of fifo_http + Cinemo +
  nbt_hwvideo (Cinemo needs ~45 % CPU for ~28 fps; with the USB sound it fell behind and the picture lagged). Used
  whenever `nbt_decoder` is installed; `decoder.off` = the old path. Full width, or with `split800` 1:1 in an 800x480
  window. 60 fps by default: asked from the phone (`NBT_VID_FPS`, core patch `nbt-aad-sdr_builder-video-fps.patch`)
  and set for the car's stream; `decoder.30fps` = 30. Car: ~7 ms decode, ~13 ms upload per picture. Details, settings, the car's video interface and the FFmpeg build:
  [DECODER.md](DECODER.md).

## Build, tools

- `build_all.py` also builds `nbt_reset` and the test tool `nbt_key`, applies the new core patch, and deletes the VM
  build folder after fetching. The payload ships `nbt_reset`; the installer creates every target folder first.
- `nbt_key`: `--watch`, `back`, `source`, `cm <fkt> <op> <bytes>` (see [WORKFLOW.md](WORKFLOW.md)).
- `scripts/nbt_reset.py`: reboot the head unit from a laptop over ENET (UDS 11 01 through the gateway, no login).
- `build_all.py` compiles with the QNX SDP 6.5.0 Windows toolchain in `local/QNX650` (`scripts/build_qnx.py`; no QNX
  VM any more, CI on a Windows runner); `--install` installs and reboots the car.

## Open issues

- Occasional drops mid-session: the phone goes silent for 5 s and the session reconnects. Seen while running on
  battery; cause not yet found.
- A OnePlus 7 Pro on Android 11 never answers the first protocol message; needs the phone's own log.

## iDrive pages (2026-12-04; the menu of 2026-11-27 before)

ConnectedDrive -> **CarPlay / Android Auto** (Multimedia until 2026-12-04) opens the main page directly (user 2026-12-04: no menu page in between, so no flash of it): iDrive's TerminalUI page, always in full screen (one look for every status): the picture while a session runs, else the connection status ("Device connected" while a session runs) and under it "Press OPTION for CarPlay Settings." (Android Auto / both, by the phone). OPTION there opens the settings. The page titles read **CarPlay** or **Android Auto** while such a phone is connected; the entry itself keeps its name (changed at run time, it broke start at boot). Settings are flag files in the package
(`/var/opt/hmi/data/rw/NbtAndroidAutoRT`); `*` = applies after a reboot, everything else at once.

| Item | Flag | Default | Read by |
|---|---|---|---|
| Settings > Connect automatically | `gate-on` when unticked | ticked | native_service before every connection; nbt_knob (bring the first session of a boot to the front) |
| Settings > Listen to audio (Listen to CarPlay / Android Auto with such a phone) | - (`/fs/ram3/nbt-aa-listen`) | - | nbt_knob: the source to Android Auto's / CarPlay's and play; ticked while that is the source, greyed out without a session |
| Settings > Hold BACK to show | `hold-back-off` when unticked | ticked | nbt_knob, every BACK press |
| Settings > Show info overlay | `panel-at-start` | unticked | nbt_decoder, every session start; the plugin also shows / hides it at once (`/fs/ram3/nbt-aa-panel-off`) |
| Advanced > Full screen display * | `split800` when unticked | ticked | boot.sh |
| Advanced > Use software decoder * | `decoder.sw` | unticked | boot.sh |
| Advanced > Limit frame rate * | `decoder.30fps` (the phone is asked for 30 fps) | unticked | boot.sh |
| Advanced > Show frame rate | `decoder.showfps` | unticked | nbt_decoder, every second |
| Advanced > Display volume changes | `decoder.novolume` when unticked | ticked | nbt_decoder, every second |
| Advanced > Use large info overlay | `decoder.panelsize` = `full` | unticked | nbt_decoder, every second |
| Advanced > Maintain Bluetooth * | `maintain-bt-on` when ticked (`maintain-bt-off` when unticked until 2026-12-03) | unticked (since 2026-12-03, user) | boot.sh, at the next boot (`/fs/ram3/nbt-cp-bt-mode`): unticked, the CarPlay-only call mode (the iPhone's calls through the car's own ring 093 / call 090 connections and natp's NAD links, no Bluetooth) and no natp shim; `cp-tel.off` (or `NBT_CP_TEL=0`) switches the mode off again without reinstalling ([CARPLAY.md](CARPLAY.md#maintain-bluetooth-advanced-and-the-carplay-only-call-mode); 2026-12-03, not car-tested) |
| Advanced > TEL to CarPlay when BT off | `tel-to-carplay` | unticked | nbt_knob, at each press: with Maintain Bluetooth unticked, the controller's TEL key opens CarPlay's Phone app instead of iDrive's Telephone menu (BACK after iDrive's jump with CarPlay in front; [CARPLAY.md](CARPLAY.md#maintain-bluetooth-advanced-and-the-carplay-only-call-mode), 2026-12-03, not car-tested) |
| Advanced > NAV to CarPlay / Android Auto (text by the phone connected) | `nav-to-phone` | unticked | nbt_knob, at each press: the controller's NAV brings the picture to the front and opens the phone's navigation: Android Auto's NAVIGATION key, CarPlay `requestUI maps:` (`carplay.nav-url` replaces the URL; [CAR_INPUTS.md](CAR_INPUTS.md#nav-key-url); 2026-12-03, not car-tested) |
| Advanced > BMW to favourite 8 | `bmw-to-fav8` | unticked | nbt_knob, at each press of the car's icon (CarPlay: the BMW icon, `/info` oemIcons; Android Auto: its "exit to car"): ticked, favourite button 8 (whatever the driver put there); unticked, MENU (iDrive's menu). CarPlay's icon: `carplay.oem-icon.png` (PNG, 16..192 px) in the package (from `local/carplay.oem-icon.png` at build time, not committed), else the car's own logo (its iPod logo in `/opt/mm/data/ipodlogo`, cut out and scaled by nbt_carplay), else a plain round icon; `carplay.oem-label` (default "BMW") (2026-12-03, not car-tested) |
| Advanced > Favourites before Recent calls | `favourites-first` | unticked | nbt_knob, at each press: with Maintain Bluetooth unticked, the steering wheel's PHONE key shows the iPhone's favourites first in the cluster instead of its recent calls ([CLUSTER-LISTS.md](CLUSTER-LISTS.md); replaces "CALL to CarPlay when BT off", `call-to-carplay`; 2026-12-03, not car-tested) |
| Advanced > Prefer rounded corners | `carplay.rounded` | unticked | nbt_carplay, at each connection: ticked, CarPlay's own rounded corners; unticked, square ones (`cornerMasks` in /info, as ChairPlay does; CarPlay only, Android Auto has no such request here; [CARPLAY.md](CARPLAY.md#notes), 2026-12-03, not car-tested) |
| Advanced > Alternative overlay position | `decoder.altoverlay` | unticked | nbt_decoder, every second: the trip box next to the phone's navigation bar (CarPlay's dock / Android Auto's rail, on the driver's side), 30 px into it and 133 px lower (user 2026-12-03); the volume popup and the frame rate box stay; unticked all keep clear of it ([DECODER.md](DECODER.md#overlay-placement); 2026-12-03, not car-tested) |
| Advanced > Restore audio source | `restore-source-off` when unticked | ticked | nbt_knob: when a session ends while Android Auto's / CarPlay's source still plays, the source the session started on comes back (radio, Bluetooth, AUX, ...; none: Android Auto's source is removed). A drop of less than 5 s is the same session |
| Advanced > Debug interaction | `decoder.debuginteraction` | unticked | nbt_decoder (every second): the picture stays hidden (session, sound, input go on), to watch what iDrive does on our pages |
| Advanced > Reboot | - | - | nbt_reset |
| Settings > Reset | removes all of the above (and the older `anamorph`, `center800`, `classic`, `decoder.hw`, `start-at-boot.off`) | - | - |

Checkboxes are raActions with raBoolModels (`PluginApp::addHandler(action, delegate)`, libAppFramework); not yet tried
in the car as of this commit.
