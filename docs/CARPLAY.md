# Wired CarPlay

<!-- SPDX-License-Identifier: GPL-3.0-only -->

Wired CarPlay on the original NBT, through its own USB port and its own Apple authentication chip: no adapter. Works
in the developer's car since 2026-11-23 (BMW F30, iPhone 15 Pro Max, iOS 17.7.2): picture, sound, the iDrive
controller, Siri, the car microphone, calls and the parking assistant. The program is `nbt_carplay` (`src/carplay/`,
GPLv3); the picture is shown by `nbt_decoder` as for Android Auto ([DECODER.md](DECODER.md)).

Wireless CarPlay: not with wired-to-wireless adapters (they need a USB role switch); see [WIRELESS.md](WIRELESS.md).
Through a bridge board (`nbt_carplay --wireless`): [WIRELESS-BRIDGE.md](WIRELESS-BRIDGE.md).

## Use

With `nbt_carplay` installed (the installer ships it) and decoder mode on (the default), plugging in an iPhone starts
CarPlay. The first time, the iPhone asks "Trust this computer?"; after that it connects by itself, also after a reboot
of the car. Unplugging it ends the session; plugging it in again starts a new one.

| File in `/var/opt/hmi/data/rw/NbtAndroidAutoRT` | Effect |
|---|---|
| `carplay.off` | Apple devices are left to the car's own iPod / USB audio support, as before |
| `carplay/` | The pairing with the iPhone (`pair-*`) and the car's AirPlay identity and paired iPhones (`airplay-*`). Deleting it makes the iPhone ask "Trust" again |
| `carplay.rounded` | "Prefer rounded corners" (Advanced): CarPlay's own rounded corners; without it (the default) square ones, from the next connection on (2026-12-03, not car-tested) |

If `nbt_carplay` ends early three times in a row, the iPhone is left alone until it is unplugged. Log of each session:
`/fs/ram3/nbt-aa-native/carplay-<session>.log`.

## How it works

The car proves to the iPhone that it is an approved accessory with Apple's authentication chip, over iAP2 (iPod
Accessory Protocol 2); then the iPhone sends its screen (H.264) and sound to the car over AirPlay, through a network
link over the USB cable. Only the car is checked: the iPhone signs nothing.

A car normally switches its USB port to device mode for this (the iPhone becomes the host). The NBT's port is host
only, so the route is the one LIVI and xcertplay (GPL-3.0, <https://github.com/shilapi/xcertplay>) use for Android
head units with the same limitation:

1. A vendor request (0x52, IN, value 0, index 4) makes the iPhone re-connect with extra USB configurations: the Apple
   USB multiplexor (`ff/fe/02`) plus a CDC NCM network function (`02/0d`).
2. Over the multiplexor: lockdown, pairing ("Trust"), TLS, then the service `com.apple.carkit.service`.
3. iAP2 over that service: identification as a CarPlay car, authentication with the chip, then CarPlayStartSession
   tells the iPhone where to connect.
4. A network link over NCM (IPv6 link-local), then AirPlay on port 7000: pairing and encryption, the screen as H.264,
   the sound streams, the microphone and the controller (CarPlay supports a rotary knob).

### Bluetooth audio off while CarPlay runs

The iPhone asks for it itself: right after a session starts it sends
the AirPlay command `disableBluetooth {deviceID: its Bluetooth address}`. nbt_carplay writes that address into
`/fs/ram3/nbt-aa-bt-off`; native_service removes the file when the session ends. nbt_knob then does what iDrive's
device configuration does when "Audio" is unticked (MOST trace 2026-11-27): FBlock 54 (Bluetooth, address 204C)
inst 00 fkt C13 op StartResultAck `{handle, address (6 bytes), selection}`, selection 01 = Audio off, 03 = telephone
and audio. The phone reconnects for a few seconds, its telephone too. When the file goes, Audio is on again at once.
While Audio is off the address is kept in `NbtAndroidAutoRT/bt-audio-restore` (written only when nbt_knob turns it
off, removed when it is on again). Left over at a start (the NBT went down during a session): Audio on at once; a
CarPlay session that comes later turns it off again. A selection the phone already has is not answered (car
2026-11-27), so once 204C has been heard, three unanswered requests count as done; before that Audio on is retried
every 5 s. Log lines `[BT]` in knob.log. `NBT_BT_AUDIO=0`
turns it off; `NBT_BT_SEL_OFF` / `NBT_BT_SEL_ON` (hex) change the two selections. While CarPlay runs, iDrive's menu
shows Audio unticked for the iPhone.

Afterwards the phone gets its own selection back, not always 03 (2026-12-02, not car-tested; from a reader's notes on
the decompiled Connectivity): 204C's device list (fkt C10) carries each device's FunctionalSupport, a word at its
address + 10, big-endian, with the selection's bits (01 telephone, 02 audio, 04 data services, 10 additional
telephone). nbt_knob keeps the last list 204C sent (iDrive asks for it, e.g. in its device list) and, when Audio goes
off, saves the phone's bits with the address in `bt-audio-restore` (`aa:bb:cc:dd:ee:ff 07`). No list, not in it, or
bits that make no sense: `NBT_BT_SEL_ON`, as before. Each list and what was taken from it are logged (`[BT]`).

Since 2026-12-04 the selection given back is the driver's own instead (user: after the CarPlay-only mode and a switch to
"Maintain Bluetooth", the car no longer connected to the iPhone at a start, also after connecting it by hand; the list
then said 01). Our changes reach iDrive's own settings, which iDrive saves when it goes to sleep, usually during a
CarPlay session; our "Reboot" (a hard reset) saves nothing changed since the last sleep. `NbtAndroidAutoRT/bt-user`
keeps the selection the driver chose in iDrive's device menu (the HMI's own C13 request, seen on 54/00), or 03 when
nbt_knob first changes the phone and none was seen. At every start that selection is set again (CarPlay-only mode after
1 min, "Maintain Bluetooth" after 20 s) unless a CarPlay session comes or a phone is the car's telephone by then; after
every give-back the phone is connected (BTDConnectAs) if no phone is the car's telephone 5 s later. A CarPlay session
drops it again as before. The device list is only logged now.

### CarPlay calls in the car's call audio

When the iPhone is also the car's Bluetooth telephone, a call on CarPlay still makes the NBT build its call connection
`090`, which mutes our outputs; its sound comes from the hands-free engine natp (`/opt/speech/bin/natp`), which writes
the io-amp input `input_stereo_4` and reads the microphone `output_multich_0` during the call (car 2026-12-01). With the
call on CarPlay that sound is silence. nbt_carplay puts the telephony stream, 48 kHz mono, in shared memory
`/dev/shmem/nbt-cp-call` (`cp_callshm.h`); `libnbt_a2i_shim.so`, loaded into natp in place of `liba2i_client.so`, writes it
into channel 2 of natp's `input_stereo_4` buffers (the downlink to the amplifier) while it is fresh, so the call plays over
`090` with the car's call volume. Channel 1, the Bluetooth uplink to the phone's Bluetooth link, is left as natp wrote it
(2026-12-03, not car-tested, no audible change expected; until then the call's sound went into both channels). When natp
writes nothing there (its own capture gets no microphone buffers because ours holds the bus), a thread in the shim plays
the call into that input with natp's handle, channel 1 silent. Everything else natp does passes to the car's library
unchanged.

The microphone bus `/output_multich_0` gives its buffers to one reader: when natp opened it first for the call, our
capture got nothing (car 2026-12-01; the cause of the calls without microphone). The shim copies natp's capture to
`/dev/shmem/nbt-cp-mic`; cp_mic.c takes it from there whenever it comes, its own capture otherwise (Siri, calls the car
does not have, a boot without the shim).

natp's channels (`natp.cfg`): `output_multich_0` carries microphone 2, microphone 1, a reference (unused on the NBT) and
the Bluetooth downlink; natp writes the Bluetooth uplink (both microphones, echo cancelled against that downlink, noise
reduced) to `input_stereo_4` channel 1 and the downlink for the amplifier to channel 2. During a CarPlay call the shim
puts the call's sound into the downlink channel of natp's capture (only if its buffers can be written, checked once per
open), so natp's echo canceller has the far end, and copies natp's uplink to `/dev/shmem/nbt-cp-mic`; cp_mic.c sends that
to the iPhone while it comes (`NBT_MIC_HF_GAIN`, default 1), the raw microphones otherwise. `/fs/ram3/nbt-cp-mic-raw`
present: neither (the raw microphones, as before). For a call (main audio stream `telephony`) our own capture opens
only after up to 1.5 s without natp's: the iPhone starts the microphone with the dialling, before natp opens the bus
(car 2026-12-01: 0.25 s later, then it got nothing). Car-tested 2026-12-01 for answered calls.

Siri (not car-tested, 2026-12-02; from a reader's notes on the decompiled NBT): natp can put out the microphones noise
reduced (no echo cancelling) on `/output_mono_MIC_Prepro` (44.1 kHz mono) when handsfreed runs its scenario
`AmxServerRecognition`, through the official DSI interface (`DSCPSpeechHandsfreeAudio`, `Nuance_ATP_Audio_Service` 1.0,
request 3 add / 4 remove). When Siri's microphone opens, cp_mic.c writes `/fs/ram3/nbt-cp-siri-mic-want`; nbt_knob adds
the scenario and writes `/fs/ram3/nbt-cp-siri-mic-ok` once handsfreed accepts it; cp_mic.c, waiting up to 0.8 s before
opening anything (one reader per bus), then captures `MIC_Prepro` (`NBT_MIC_PREPRO_GAIN`, default 1), the raw
microphones otherwise. Never while a telephone connection is in 100E's table: Bluetooth ring 093 / second phone 163,
Bluetooth call 090 / 160, eCall 015, telematics 048 / 065, A4A / voice interaction 1e0 / 1e6 / 1ec (2026-12-03, the list
from the knowledge base shared with us; before only 090, 093, 160, 048, 065), nor while the iPhone reports a call
(`/fs/ram3/nbt-aa-phonecall`, from ringing / dialling on): the scenario also writes `input_stereo_4` channel 2, which the
car's own ring player needs. One appearing removes the scenario at once (also the iPhone's call, before 093 / 090 come)
and cp_mic.c goes back to the raw microphones. Refused or unanswered: the
raw microphones, asked again after 60 s. `NBT_SIRI_PREPRO=0` (nbt_knob) / `NBT_MIC_PREPRO=0` (nbt_carplay) off. Log
lines `[Siri]` in knob.log, `mic: Siri:` in the CarPlay log.

natp loads its libraries only at its start, and stopping it resets the head unit (car 2026-12-01). The starter launches
it once the HMI has started (`/dev/shmem/HmiStarted`), so boot.sh, started when the HMI creates our plugin, links the
shim as `/opt/speech/lib/liba2i_client.so` first (process manager link, memory only) at every boot, if natp is not running
yet. Guard: `a2i-shim.trying` is written before the link and removed once natp has run 60 s with the shim; if it is
still there at a boot, that boot goes without the shim. `a2i-shim.sh off` / `on` turns the link off / on from the next
boot (`a2i-shim.off`); `a2i-shim.sh status` shows the link, natp's libraries and the logs (`/fs/ram3/nbt-aa-boot.log`,
`/fs/ram3/nbt-a2i-shim.log`). Car-tested 2026-12-01: call sound over `090` with the radio on, the microphone in every
call.

### Maintain Bluetooth (Advanced) and the CarPlay-only call mode

"Maintain Bluetooth *" in iDrive's Advanced settings (2026-12-03, not car-tested), unticked by default (user
2026-12-03; it was ticked by default before). Ticked (`maintain-bt-on` in the package): everything above, as before
(the iPhone stays the car's Bluetooth telephone with Audio unticked while CarPlay runs, its calls over `090` through
the shim, iDrive's phone menu kept). Unticked: the CarPlay-only call mode, after the next reboot. The mode is decided once per boot by boot.sh, like the shim's link, and kept in
`/fs/ram3/nbt-cp-bt-mode` (`on` / `off`); in the `off` mode the shim is not linked at all (`a2i-shim: not linked
(Maintain Bluetooth off)` in `/fs/ram3/nbt-aa-boot.log`). In the `off` mode the iPhone is no Bluetooth telephone of the
car during CarPlay, and its calls are played the car's own way: the ring over the car's ring connection 093, the call
over natp's NAD links (echo cancelled) and the call connection 090, iDrive's call volume. It follows the knowledge base
shared with us (car-proven there, written anew here; nothing of it is car-tested in this car yet). Values still to
collect in the car: [CAR_INPUTS.md](CAR_INPUTS.md). In detail:

- Bluetooth selection: while CarPlay runs, nbt_knob sets the iPhone's selection to `00` (telephone and audio unticked)
  instead of `01`, so the car builds no Bluetooth call for it; afterwards the phone's own selection comes back as above
  (`[BT] ... Audio off, telephone off (selection 00 ...)` in knob.log). Car 2026-12-03: the iPhone stayed connected
  with `00` alone, so it is also disconnected the way iDrive's device menu does it (`BTDDisconnectAs 03`, 54/00 fkt
  C12, read from HmiMain3D) and connected again after the session (`BTDConnectAs`, C11, with its telephone / audio
  bits): [CAR_INPUTS.md](CAR_INPUTS.md#bt-sel-00-reconnect). Car 2026-12-03 again: still connected. Also, `/info`
  lists the car's own Bluetooth address in `bluetoothIDs` (after the bridge board's / ours; nbt_knob reads it from 204C,
  54/00 fkt 201 BD_Address, into `/fs/ram3/nbt-bt-own-addr`), so the iPhone takes the car's Bluetooth for this CarPlay
  car, as with built-in CarPlay; the package file `carplay.no-car-btid` leaves it out
  ([CAR_INPUTS.md](CAR_INPUTS.md#bt-own-id)). The Bluetooth unit's MOST address is not fixed (car 2026-12-03: 204B on
  one boot, 204C on others): nbt_knob learns it from its answers on 54/00 (also to iDrive), and asks 2040..205F for
  `BD_Address` when it has heard nothing 5 s after its start (`[BT] the Bluetooth unit is at ...`); the telephone
  unit's (50/xx, 204E before) is learned the same way.
- Telephony rate: the iPhone is offered telephony and its microphone at 8 kHz mono only (wired; before and with
  Maintain Bluetooth ticked: 8, 16 or 24 kHz), the rate of the car's NAD links the call runs through, so the voice is
  not resampled. `NBT_NAD_16K=1` or the package file `nad-16k` tries 16 kHz on the NAD links and offers 16 kHz instead
  ([CAR_INPUTS.md](CAR_INPUTS.md#nad-16k)). The CarPlay log's first line of the mode: `tel: Maintain Bluetooth off`.
  Wireless CarPlay keeps its Opus formats: the voice comes decoded at 48 kHz and is brought down to the NAD rate with
  averaging (a simple low-pass), the uplink goes up to the microphone's Opus rate.
- The call plan (`cp_callplan.c`, pure logic, host test `test_callplan_host.c`): from the iPhone's call state and its
  telephony stream, when the ring and the call paths go up and down. Phases idle, ring prep, ringing, answered, up
  prep, active. Ringing (incoming): our microphone and its scenario released first (at most 1.5 s), CarPlay on screen,
  then the ring path; connecting / active: the ring stops at once; the telephony stream: the call path (after the
  microphone, at most 1.5 s). "Disconnected" alone does not end a call whose stream is open (a second call keeps it):
  the stream's end does, or 15 s after "disconnected"; answered without a stream for 5 s: back to idle. A second call's
  ringing and end leave the first alone; when it becomes the call, the paths stay. A path that fails goes down and is
  not tried again until the call is over; its sound then plays in the media mix as before (never silent). A telephone
  connection of someone else: everything down, nothing up while it lasts. Not car-tested.
- The runtime (`cp_tel.c`, wired and wireless; wireless was left out until the car showed 2026-12-03 that the user's
  CarPlay is wireless, its calls then stayed in the media mix at the entertainment volume): the plan gets the iPhone's call state (with its CallUUID) and the telephony
  stream's opening and end; the ringtone (`alert`) and the voice (`telephony`) go to their paths while those are up,
  nowhere while they come up, and to the media mix as before otherwise. One worker thread carries the plan's actions
  out, downs before ups. With nbt_knob, which holds the audio manager's DSI client: `/fs/ram3/nbt-cp-tel-want`
  (`ring` / `scenario` / `call` and a counter, rewritten every second; nbt_knob lets go when it stops) and
  `/fs/ram3/nbt-cp-tel-have` (`<what> waiting / ok / failed`, or `none`, with the counter of the want it answers, so an
  answer left from an earlier call is never taken). Log lines `tel:` in the CarPlay log, `[Tel]` in
  knob.log.
- Ring path (connection 093): `/input_stereo_4` (44100 Hz, 2 channels) opened first (the focus wakes the car's ring
  player, which opens the same input, and the router serves its first writer only), then nbt_knob takes the audio
  manager's focus for the pair (0x80, 0x01) over DSI (`DMMAudioManagement` / `AudioManagement` 1.0: the info ids
  0x80000000..7 registered with a fresh registration id, RegisterResponses, RequestFocus, StartAudio, MakeAudible,
  SetAudible; ErrorAudio = failed; down: ReleaseFocus, StopAudio, UnregisterResponses). The ringtone, resampled to
  44100, goes into channel 2; channel 1, the Bluetooth chip's uplink, stays silent. The car builds 093, mutes the
  radio and shows its ringtone volume. Not up within 7 s, or 50 failed writes in a row: down, and the ringtone plays in
  the media mix. How the registration id goes with the DSI messages is not known:
  [CAR_INPUTS.md](CAR_INPUTS.md#am-registration). Our own 093 / 090 are no call of the car's own for nbt_knob (no
  `/fs/ram3/nbt-aa-call`, not "interrupting").
- Call path (connection 090, with natp's echo cancelling): nbt_knob adds natp's scenario `AmxHandsfree_NAD` through
  handsfreed (`DSCPSpeechHandsfreeAudio`, request 3, answered 0 within 5 s; not `AmxHandsfreeRefCh_NAD`, whose echo
  reference is flat without the external amplifier's connection). Then nbt_carplay runs the NAD links at 8 kHz mono
  (4 packages of 128 bytes, client timeout 150 ms, cookie 0x0ABABABA): `/input_mono_3` gets the far end (also natp's
  echo reference), started after a first "no buffer", primed with 14 frames, then one 64-sample frame every 8 ms on an
  absolute clock (the server never throttles a writer), from a jitter buffer (500 ms; played from 60 ms on, trimmed
  back to 60 ms above 200 ms, silence for gaps: [CAR_INPUTS.md](CAR_INPUTS.md#jitter-values)); `/output_mono_3` gives
  natp's uplink (echo cancelled, noise reduced) for the iPhone's microphone. Then nbt_knob takes the focus (0x15, 0x01):
  the car builds 090, mutes the radio, shows its phone call volume. A capture GetNotification that fails, 50 failed
  writes in a row, or a step not done in time: the call path goes down and the voice plays in the media mix until the
  call ends. Down: `/output_mono_3` first (an eCall needs that bus), the writer, `/input_mono_3`; then nbt_knob releases
  the focus, unregisters, and removes the scenario (if it was answered 0 or not at all). Whether handsfreed accepts
  our scenario requests at all: [CAR_INPUTS.md](CAR_INPUTS.md#handsfreed-scenarios).
- Microphone: from the ringing (or the telephony stream of a call dialled out) to the end of the call the plan holds
  the microphone: cp_mic.c closes its own capture and does not ask for Siri's scenario (nbt_knob removes it), since a
  capture bus is served to its first reader only and natp's call scenario needs the microphones; the ring and call
  paths wait for that (at most 1.5 s). During the call the iPhone gets natp's uplink from `/output_mono_3`, and 20 ms of
  silence whenever nothing came for 40 ms (a steady stream, or the far end hears nothing). Afterwards, or when the call
  path failed (the call in the media mix), our own capture opens again; Siri asks for its scenario again at its next
  microphone. Log lines `mic: the call plan` / `mic: natp's uplink from the call path`.
- Screen and keys (user 2026-12-03 after the first car test; not car-tested):
  - One state per call in the HMI plugin (`CallScreen` in `aa_entry_plugin.cpp`; car 2026-12-03, user: the separate
    hooks before it clashed with each other and with iDrive's own reactions). Decided once when the call starts
    (`/fs/ram3/nbt-aa-phonecall` appears): where the driver was, CarPlay or iDrive.
  - On "ringing" CarPlay comes to the front if it was hidden (nbt_carplay's show request, marked "call"), so the
    iPhone's call screen is in front. During the call the call screen is CarPlay's: when our page loses the focus
    without an iDrive key of the driver's, the plugin takes it back, with BACK when a PHONE press caused it (iDrive jumps
    to its Telephone menu / Bluetooth page on that key, which cannot be blocked; BACK keeps iDrive's history as it was)
    and the show request otherwise. An iDrive key of the driver's during the call is their choice: nothing more for that
    call except taking a PHONE jump off again (BACK 1.2 s after the press).
  - After the call (no flag for 1 s): started in CarPlay, CarPlay stays (iDrive takes the screen when our 090 ends: the
    show request, for 4 s). Started in iDrive: back to that screen; iDrive's own return is left alone, a PHONE hang-up's
    jump page is taken off (BACK), and if CarPlay is still in front then, BACK once more. Every step is in the plugin
    log as `call screen: ...`.
  - The steering wheel's PHONE key answers / ends the call over CarPlay's telephony HID as before (our own 093 / 090 no
    longer count as the car's call); nbt_knob tells the plugin of the press ("6" in `/fs/ram3/nbt-aa-phone-back`).
  - The controller's TEL key (bit 40, "MAP" in `ccs_decoder.hpp`'s names; on this car's controller the key after NAV is
    TEL and "COM" is RADIO) with "TEL to CarPlay when BT off" ticked (Advanced, `tel-to-carplay`, off by default):
    CarPlay's Phone app instead of iDrive's Telephone menu, which has no phone in this mode. Unticked, the key is
    iDrive's. The steering wheel's PHONE key without a call shows the iPhone's recent calls in the cluster
    ([CLUSTER-LISTS.md](CLUSTER-LISTS.md); "CALL to CarPlay when BT off" until 2026-12-03). nbt_knob writes `/fs/ram3/nbt-cp-ui`, nbt_carplay sends the iPhone `requestUI` with `mobilephone:` (the
    package file `carplay.tel-url` replaces the URL). iDrive still jumps to its Telephone menu: with CarPlay in front
    the plugin sends BACK as soon as our page loses the focus (straight back to CarPlay), with CarPlay hidden the show request
    (MENU first until 2026-12-04). [CAR_INPUTS.md](CAR_INPUTS.md#tel-key-url).
  - Plugin log: `phone button: ...`, `TEL / phone button: ...`, `call over: ...`, `BACK to iDrive`; whether BACK lands
    where it should: [CAR_INPUTS.md](CAR_INPUTS.md#phone-key-jump).
- Safety (each rule from a car session in the knowledge base): a client that dies keeps its focus (the radio stays
  muted), so before every focus / scenario request nbt_knob lists what it holds in `/fs/ram3/nbt-cp-tel-held`, and a
  nbt_knob that starts releases / removes what it finds there, then deletes it. A telephone connection of someone else
  in 100E's table (093, 163, 090, 160, 015, 048, 065, 1e0, 1e6, 1ec, our own 093 / 090 excepted while we hold or
  release their focus): everything down at once, nothing up while it lasts (`/fs/ram3/nbt-cp-tel-foreign`; the call
  plays in the media mix). The kill switch, without reinstalling: `NBT_CP_TEL=0` in the environment, or the package
  file `cp-tel.off` (boot.sh sets it): Maintain Bluetooth off then behaves as on, only without the shim (it was not
  linked at boot). Not car-tested.

## The car's authentication chip

`dev-i2c` (`/opt/sys/etc/i2c-conf_x86.cfg`) has it on I2C bus 0 as slave `acp`, address 0x20, node
`/dev/i2c/i2c_0/acp`. Registers from 0: `03 01 02 00 00 00 02 00`: device version 0x03 = **authentication chip 2.0B**,
firmware 1, protocol 2.0 (RSA-1024 with SHA-1). Its certificate (908 bytes, PKCS#7) was issued by "Apple iPod
Accessories Certification Authority" and expired in 2021. The iPhone accepts both the old chip and the expired
certificate for CarPlay. A signature takes about 1.5 s. The chip answers when its register number is written first
and the read follows after a pause.

## Parts of nbt_carplay

native_service starts it when an Apple device is plugged in; the picture goes into `annexb.fifo` for nbt_decoder and
the keys come from nbt_knob's `input.fifo`, as for Android Auto. One run = one iPhone session.

| Part | What it does |
| --- | --- |
| `cp_usb.c` | The CarPlay configuration (vendor request 0x52 if needed), the multiplexor's pipes, the NCM function's data interface (alternate 1) and its MAC address. If the USB stack does not report the new interfaces within 3 s, it connects again. An iPhone plugged in at boot is taken by the car's iPod handlers (`io-fs-media` / `io-audio -dipod`, started by `vdev-medialaunch`); when every interface is held, the handlers of that device are ended |
| `cp_lockdown.c` | Multiplexor, lockdown, pairing (the record is kept; an iPhone that forgot it is paired again), TLS session (its contexts freed after a failed handshake, before a session is started again and at the end), `com.apple.carkit.service` |
| `cp_iap2.c`, `cp_acp.c` | iAP2 link, identification, authentication with the chip, power, subscriptions, HID media remote, CarPlayStartSession for each CarPlayAvailability; NowPlaying -> `/fs/ram3/nbt-aa-media`; CallStateUpdate -> the call state (an update with an empty or unknown status is ignored, the state stays: 2026-12-03, not car-tested) |
| `cp_ncm.c`, `cp_net_lwip.c`, `lwip_port/` | NTB16 blocks <-> Ethernet frames <-> lwIP 2.2.1 inside the process (the car's network is not touched), IPv6 link-local address from the MAC. Frames out go through a queue of 128 and a sender thread of their own, so a slow USB write never holds lwIP's thread (a full queue drops the frame, TCP sends it again; 2026-12-03, host-tested with `test_ncm_host.c`, not car-tested) |
| `cp_airplay.c`, `cp_bplist.c`, `cp_crypto.c` | AirPlay: /info (1280x480, knob, no touch), pair-setup (SRP, PIN 3939, Ed25519 with Monocypher; the iPhone's proof compared in constant time, the SRP secrets and the session's keys wiped after use), pair-verify (X25519), encrypted control connection, auth-setup (the chip), SETUP, event connection, timing, feedback. The screen, sound and microphone belong to the last connection that finished pair-verify: an older one's SETUP of streams is refused (403), its TEARDOWN and its end leave them alone (2026-12-03, not car-tested) |
| `cp_screen.c` | Screen stream (type 110) decrypted, AVCC -> Annex B with an access unit delimiter after each frame. On a still screen the iPhone sends no frames, so after 3 s without one it is asked for a key frame (nbt_decoder hides its window after 5 s without a picture) |
| `cp_audio.c`, `cp_mic.c` | LPCM streams -> 48 kHz stereo -> media `input_stereo_1`; prompts on it too or, while another source plays, `input_stereo_3` over b8 (as for Android Auto); microphone `/output_multich_0` -> the iPhone |
| `cp_input.c` | Knob turns -> knob wheel, tilts -> knob x / y, push -> select, BACK -> back, media keys -> media HID, voice -> Siri, the steering wheel phone button (79) -> the telephony HID: hook switch while a call rings or is held, drop while one is dialled or active (`call ringing` / `call active` lines from the iPhone's CallStateUpdate in the log). `NBT_KNOB_INVERT=1` turns the wheel around |

## Debugging

Run by hand with native_service stopped (or `carplay.off`) and the iPhone plugged in:

```
LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib ./nbt_carplay --stop-after STEP [--seconds N] [--pcap F] [--dump F] [--audio-dump D]
```

`--stop-after usb` (configuration, pipes, NCM interface up), `iap2` (CarPlayStartSession sent), `net` (the iPhone
connected to port 7000 over NCM), `airplay` (pairing done, screen stream set up), `video` (60 frames written); it ends
N seconds (default 15) later. `--pcap` writes every NCM frame (Wireshark), `--dump` the H.264 (ffplay), `--audio-dump`
one WAV per audio stream. `--fifo none` writes no picture; also `--no-audio`, `--no-mic`, `--knob-invert`.

`nbt_carplay_probe` (`src/carplay/nbt_carplay_probe.c`) tests single steps without a session: `acp` (the chip's
version, certificate and a test signature), `usb` (the iPhone's USB configurations), `usb carplay` (the same after
the vendor request), `lockdown`, `carkit`.

On a PC: `src/carplay/test_ncm_host.c` (two lwIP stacks over NTB16 in random pieces: neighbour discovery, 2 MB TCP
echo, UDP) and `src/carplay/test_airplay_host.c` with `scripts/carplay_test.py` (the iPhone's side of /info, pairing,
encrypted control, auth-setup, SETUP, screen frames, audio packets, event connection, timing, feedback, TEARDOWN).
`src/carplay/test_callplan_host.c` runs the call plan through the iPhone's call sequences (72 checks).
`src/carplay/test_bplist_host.c` checks the binary property lists alone (strings with emoji both ways, a count larger
than the data, references that expand without end); the build line is in its header.

## Notes

- The pairing keys (two RSA-2048) take about 35 s to make on the car; they are made once and kept.
- The iPhone 15 Pro Max offers 4 USB configurations normally and 6 after the vendor request; 5 and 6 are the CarPlay
  ones.
- No AAC is offered to the iPhone (audio type 102 is left out): the sound comes as LPCM.
- `primaryInputDevice` is 3 (knob); xcertplay uses 1 (touch).
- Corners: unticked "Prefer rounded corners" (the default) sends `cornerMasks` true in the display's description and
  no safe area in its view area (the screen masks its own corners, the iPhone draws none: square corners); ticked,
  neither, with a full-screen safe area (the iPhone's rounded default, as before). The keys as ChairPlay (GPL-3.0,
  `display.corners`) sends them, written here again. The CarPlay log's `/info corners:` line says which.
  Unticked, nothing is added, as before. CarPlay only: Android Auto's service discovery here has no such field.
- `rightHandDrive` in /info follows the car's driving side (2026-12-03, not car-tested; before, always false): the
  dock goes to the driver's side. native_service decides the side before every session (`NBT_DRIVE_SIDE`, the package
  file `drive-side` with `left` / `right`, the car once its source is known, else left: see
  [CAR_INPUTS.md](CAR_INPUTS.md#drive-side-source)) and passes it as `NBT_DRIVE_SIDE`; the CarPlay log's `/info` line
  says which.
- AirPlay's timing clock (the NTP-like time in the timing answers and `/feedback`) runs on `CLOCK_MONOTONIC`, started
  at the wall clock's value, and so do the timed waits (USB transfers, lwIP, the wireless iAP2 tunnel): the car sets its
  wall clock while running (2026-12-03, not car-tested; before, `CLOCK_REALTIME`; as the GPL fork of this code did).
