# Inputs that only the car can give

Some values and behaviours in the code could not be learned from this repository, the knowledge base shared with us
or a PC. Each one is marked `CAR-INPUT(<id>)` in the code, with a provisional value that keeps things safe, and has a
section here: what is unknown and why it matters, what to do in the car, and what to send back.

Commands for the car follow [WORKFLOW.md](WORKFLOW.md#ssh-shortcut) (`%CAR%`), one per step, in `cmd` in the
repository folder. The car has no `head` (`sed -n 1,20p` instead) and its `grep` has no `-A` / `-B` / `-H`. A file to
the car: `%CAR% "cat > /path" < localfile`; from the car: `%CAR% "cat /path" > localfile`.

## drive-side-source

**Unknown:** where the car keeps whether it is left- or right-hand drive (vehicle order, coding, a MOST or DSI
property). CarPlay's dock and Android Auto's rail go to the driver's side, and nbt_decoder keeps its overlays clear of
them. Until it is known, native_service takes the side from `NBT_DRIVE_SIDE`, then the package file `drive-side`
(`left` / `right`), then `/fs/ram3/nbt-aa-drive-side-car` (nothing writes it yet), else left
(`nbt_native_service.c`, `drive_side()`). A right-hand drive car works today with the package file.

**In the car:**

1. What native_service decided at the last session:
```
%CAR% "cat /fs/ram3/nbt-aa-drive-side"
```
2. The same in its log:
```
%CAR% "grep 'driving side' /fs/ram3/nbt-aa-native/native.log"
```
3. Which of the car's own programs name a driving side (a search, not a known source; each line is a file that
   contains the word):
```
%CAR% "grep -l -i -e righthanddrive -e lefthanddrive -e drivingside -e handdrive /opt/hmi/bin/* /opt/sys/bin/* 2>/dev/null"
```
4. The same in the HMI's configuration files:
```
%CAR% "grep -r -l -i -e righthanddrive -e lefthanddrive -e drivingside -e handdrive /opt/hmi/etc /opt/conf /etc 2>/dev/null"
```
5. Only for a right-hand drive car, the override (applies at the next session):
```
%CAR% "echo right > /var/opt/hmi/data/rw/NbtAndroidAutoRT/drive-side"
```

**Send back:** the output of steps 1 to 4, and whether the car is left- or right-hand drive. If step 3 or 4 names a
file, its name is the lead to follow (then a MOST trace or that file's contents will be asked for).

## cp-navbar-width

**Unknown:** how wide CarPlay's dock is in our 1280x480 picture. nbt_decoder keeps its overlays clear of it, or puts
them right next to it with "Alternative overlay position" (`nbt_decoder.c`, `CP_NAVBAR_W`, provisional 140 px, a little
wider than it looks so that nothing covers it). `decoder.cpbar` in the package overrides it at once (read every second).

**In the car** (CarPlay on screen, parked):

1. iDrive: Settings > Advanced: tick "Show frame rate" and "Alternative overlay position". The frame rate box now sits
   at the dock's edge (140 px from the driver's side).
2. Try a width, e.g. 120 (the box moves within a second):
```
%CAR% "echo 120 > /var/opt/hmi/data/rw/NbtAndroidAutoRT/decoder.cpbar"
```
3. Repeat step 2 with other numbers until the box's edge just touches the dock's edge without covering it. Then the
   log line with the places:
```
%CAR% "grep overlays: /fs/ram3/nbt-aa-native/nbt_decoder-*.log"
```
4. Back to the built-in value:
```
%CAR% "rm /var/opt/hmi/data/rw/NbtAndroidAutoRT/decoder.cpbar"
```

**Send back:** the number from step 3 (and whether the dock looked the same on the home screen, in Maps and in Music),
or a photo of the screen with the box at a known width.

## aa-navbar-width

**Unknown:** the same for Android Auto's rail (`AA_NAVBAR_W`, provisional 110 px); `decoder.aabar` overrides it.

**In the car** (Android Auto on screen, parked):

1. iDrive: Settings > Advanced: tick "Show frame rate" and "Alternative overlay position".
2. Try a width, e.g. 90:
```
%CAR% "echo 90 > /var/opt/hmi/data/rw/NbtAndroidAutoRT/decoder.aabar"
```
3. Repeat step 2 until the box just clears the rail; then:
```
%CAR% "grep overlays: /fs/ram3/nbt-aa-native/nbt_decoder-*.log"
```
4. Back to the built-in value:
```
%CAR% "rm /var/opt/hmi/data/rw/NbtAndroidAutoRT/decoder.aabar"
```

**Send back:** the number from step 3 (full screen display; it may differ in split screen, where there are no overlays).

## bt-sel-00-reconnect

**Unknown:** with "Maintain Bluetooth" unticked, nbt_knob sets the iPhone's Bluetooth selection to `00` (telephone and
audio unticked) while CarPlay runs, instead of `01` (`nbt_knob.cpp`, `g_btSelOff`). Car 2026-12-03: 204C takes `00`
(`handle ...: done`), but the iPhone stayed connected. So nbt_knob now also disconnects it as iDrive's device menu does
(`BTDDisconnectAs`, 54/00 fkt C12, profiles 03; read from HmiMain3D, where it sits next to the car-proven selection
C13), and connects it again after the session (`BTDConnectAs`, C11, with the phone's telephone / audio bits). Not
known: whether 204C takes our C11 / C12, whether the iPhone stays disconnected or connects again by itself, and whether
it comes back afterwards. If it connects again, the car builds its own Bluetooth call next to ours.

**In the car** (iDrive: Settings > Advanced: untick "Maintain Bluetooth *", reboot, plug in the iPhone):

1. The mode of this boot:
```
%CAR% "cat /fs/ram3/nbt-cp-bt-mode"
```
2. What nbt_knob sent and what 204C answered (look for `BTDDisconnectAs 03` and `handle ... (fkt C12): done`):
```
%CAR% "grep -e '\[BT\]' -e '\[Tel\]' /fs/ram3/nbt-aa-native/knob.log"
```
3. In iDrive's device list (Settings > Mobile devices): is the iPhone connected? Its ticks (telephone, audio)? On the
   iPhone (Settings > Bluetooth): the car connected or not? A photo is enough.
4. Wait two minutes with CarPlay running and do step 2 again.
5. Unplug / end CarPlay, wait 30 s, do step 2 again (look for `BTDConnectAs`), and check that the iPhone is connected
   to the car again.

**Send back:** the outputs of steps 1, 2, 4 and 5, and what steps 3 and 5 showed.

## bt-own-id

**Unknown:** with "Maintain Bluetooth" unticked the iPhone stayed connected to the car's Bluetooth (car 2026-12-03).
Until then `/info` told it only the bridge board's Bluetooth address (wireless) or a made-up one (wired), so to the
iPhone the car's own Bluetooth was another device. Now nbt_knob reads the car's own address from 204C (54/00 fkt 201
`BD_Address`, from HmiMain3D's Bluetooth proxy) and nbt_carplay adds it to `bluetoothIDs` in this mode. Car
2026-12-03: some boots the iPhone left the car's Bluetooth, some not; /info can come before 204C answers, so the
address is also kept in the package (`bt-own-addr`) and used from the next boot on. Not known:
whether the iPhone then leaves the car's Bluetooth while CarPlay runs, whether it comes back after, and whether
wireless CarPlay still finds the bridge board at the next start. The package file `carplay.no-car-btid` leaves the
address out again.

**In the car** (Maintain Bluetooth unticked, after the reboot, CarPlay connected):

1. nbt_knob: the car's address, the disconnect and its answer:
```
%CAR% "grep -e 'own Bluetooth' -e BD_Address -e BTDDisconnectAs -e BTDConnectAs -e 'fkt C1' /fs/ram3/nbt-aa-native/knob.log"
```
2. nbt_carplay: what /info listed, and whether the iPhone asked for the car's Bluetooth off:
```
%CAR% "grep -h -e bluetoothIDs -e disableBluetooth /fs/ram3/nbt-aa-native/carplay-*.log"
```
3. On the iPhone, Settings > Bluetooth: is the car connected? In iDrive, Settings > Mobile devices: is the iPhone?
4. If wireless CarPlay no longer starts: switch it off and reboot (then send step 1 and 2 of the run before):
```
%CAR% "touch /var/opt/hmi/data/rw/NbtAndroidAutoRT/carplay.no-car-btid"
```

**Send back:** the outputs of steps 1 and 2 and what step 3 showed.

## bt-device-list-offset

**Unknown:** the existing restore code (patch 0018, "the phone's own selection back") takes the phone's bits from 204C's
device list (54/00 fkt C10) at the phone's address + 10 (`btListSel`), from a reader's notes, not checked in this car.

**In the car:**

1. Open iDrive's device list (Settings > Mobile devices) once, so 204C sends it; then:
```
%CAR% "grep -e 'device list' -e FunctionalSupport -e 'NOT taken' /fs/ram3/nbt-aa-native/knob.log"
```
2. The phone's address and its ticks in iDrive's list (telephone, audio, and others), from the screen.

**Send back:** the output of step 1 and the ticks. The log line names the offset it found the address at and the word
taken at + 10; if the bits do not match the ticks, the bytes of the list line give the right place.

## nad-16k

**Unknown:** whether the car's NAD links (`/input_mono_3`, `/output_mono_3`, natp's `AmxHandsfree_NAD`) also run at
16000 Hz (NOT PROVEN in the knowledge base shared with us; 8000 Hz is). With "Maintain Bluetooth" unticked the iPhone
is offered telephony at the NAD rate: 8 kHz by default (`cp_tel.c`); the package file `nad-16k` makes it 16 kHz (better
voice, if the links take it).

**In the car** (Maintain Bluetooth unticked, after the reboot):

1. A call at 8 kHz first, as a reference; then the switch (applies at the next CarPlay connection):
```
%CAR% "touch /var/opt/hmi/data/rw/NbtAndroidAutoRT/nad-16k"
```
2. Unplug and plug in the iPhone, make a call, both sides talk. Then the call lines of the CarPlay log:
```
%CAR% "grep -h -e 'tel:' -e telephony /fs/ram3/nbt-aa-native/carplay-*.log"
```
3. Back to 8 kHz:
```
%CAR% "rm /var/opt/hmi/data/rw/NbtAndroidAutoRT/nad-16k"
```

**Send back:** the output of step 2, and how both sides sounded at 8 and at 16 kHz (or that the call path failed at 16
kHz: the log says so).

## am-registration

**Unknown:** how a DSI client of the audio manager (`DMMAudioManagement` / `AudioManagement`) passes the "registration
id" with which the knowledge base registers the info ids 0x80000000..7 and asks for RegisterResponses /
UnregisterResponses. nbt_knob takes it to be the DSI stream's last argument (`DsiClient::sendStream`; 0 in every other
request of this project): `NBT_AM_REG=header` (the default). `NBT_AM_REG=payload` appends it to the pair instead,
`NBT_AM_REG=none` leaves it out. Without the right one, StartAudio / SetAudible may never come: the ring and call
paths then fail after 3 s and the call plays in CarPlay's sound, as before.

**In the car** (Maintain Bluetooth unticked, after the reboot; a call to the iPhone, not answered):

1. What nbt_knob sent and every answer of the audio manager:
```
%CAR% "grep -e '\[Tel\]' -e 'update id' -e 'RX type' /fs/ram3/nbt-aa-native/knob.log"
```
2. What nbt_carplay saw:
```
%CAR% "grep -h tel: /fs/ram3/nbt-aa-native/carplay-*.log"
```
3. Only if step 1 shows no StartAudio: the other way, for the service's next run (restart from iDrive's page or
   reboot), by adding `export NBT_AM_REG=payload` as the second line of boot.sh:
```
%CAR% "cat /var/opt/hmi/data/rw/NbtAndroidAutoRT/boot.sh" > boot.sh
```
   (edit the copy, then)
```
%CAR% "cat > /var/opt/hmi/data/rw/NbtAndroidAutoRT/boot.sh" < boot.sh
```

**Send back:** the outputs of steps 1 and 2 (for each way tried), and whether the ring was heard and the radio muted.

## jitter-values

**Unknown:** the call path's jitter buffer between the iPhone's bursts and the NAD links' 8 ms clock (`cp_tel.c`):
500 ms long, played from 60 ms on, trimmed back to 60 ms when above 200 ms. These are the knowledge base's values
(1-2 gaps per call at its start, no trims in its car, wired), provisional here. Wireless CarPlay (through the bridge
board) starts at 100 ms and trims above 300 ms: a guess from the iPhone's own audioLatencyMs (80), not from a car.
`NBT_CALL_JITTER="<start>,<trim>"` (ms)
overrides them for a run (as `NBT_AM_REG` in boot.sh, see [am-registration](#am-registration)).

**In the car** (Maintain Bluetooth unticked, a call of a minute or more, both sides talking):

1. The call path's counts at the end of the call:
```
%CAR% "grep -h -e 'tel: call' /fs/ram3/nbt-aa-native/carplay-*.log"
```

**Send back:** the output (gaps, trims, samples dropped per call) and how the far end sounded (gaps, delay).

## handsfreed-scenarios

**Unknown:** whether handsfreed (`DSCPSpeechHandsfreeAudio` / `Nuance_ATP_Audio_Service` 1.0) accepts our requests
3 AddAmxAudioScenario / 4 RemoveAmxAudioScenario and answers them (0x80000003 / 0x80000004 with a u32 result, 0 = OK),
for Siri's `AmxServerRecognition` (patch 0019) and the call's `AmxHandsfree_NAD` (the CarPlay-only call mode). From a
reader's notes and the knowledge base, not from this car.

**In the car:**

1. Siri (Maintain Bluetooth either way, no call): hold the steering wheel's voice button, ask Siri something; then:
```
%CAR% "grep -e '\[Siri\]' /fs/ram3/nbt-aa-native/knob.log"
```
2. What Siri's microphone used:
```
%CAR% "grep -h 'mic: Siri' /fs/ram3/nbt-aa-native/carplay-*.log"
```
3. The call's scenario (Maintain Bluetooth unticked, after the reboot): make a call from CarPlay; then:
```
%CAR% "grep -e AmxHandsfree_NAD -e '\[Tel\]' /fs/ram3/nbt-aa-native/knob.log"
```

**Send back:** the outputs; for each scenario whether an "AddAmxAudioScenario(...): result" line came and its number.

## phone-key-jump

**Unknown:** iDrive jumps to its Telephone menu on the steering wheel's PHONE key (the knowledge base: HMI state
0x0cca, not offered to the active screen, cannot be blocked; car 2026-12-03: it does, also with CarPlay hidden). This
project cannot see that state. With "Maintain Bluetooth" unticked the plugin's call screen state
(`aa_entry_plugin.cpp`, `CallScreen`) uses iDrive's own BACK to undo the jump, and BACK / the show request to end a call
on the screen it started on (see CARPLAY.md). Car 2026-12-03: without a Bluetooth phone the key may also open iDrive's
Bluetooth page. Not known: whether BACK leaves the Telephone menu to the screen before it (car 2026-11-17: BACK goes back in
iDrive's history, from other screens), whether the jump comes within 1.2 s, and whether a press that does not jump
then gets a needless BACK.

**In the car** (Maintain Bluetooth unticked, after the reboot):

1. With the radio on screen, have the iPhone called: CarPlay should come to the front. Answer with the PHONE key, wait
   5 s, end with the PHONE key: CarPlay should stay or come back after each press, and the radio screen come back
   after the call. Then once more with the radio on screen, but press RADIO during the ring (you chose a screen): after
   the call it should stay on the radio. Then the plugin's lines:
```
%CAR% "grep -e 'call screen' -e 'BACK' -e 'show request' /fs/ram3/nbt-aa-plugin.log"
```
2. nbt_knob's lines for the key:
```
%CAR% "grep -e 'phone button' -e PHONE /fs/ram3/nbt-aa-native/knob.log"
```

**Send back:** the outputs, and what the screen did after each press (Telephone menu seen? for how long? CarPlay back?
the radio back after the call?).

## tel-key-url

**Unknown:** how the car asks the iPhone to open one of its CarPlay apps. nbt_carplay sends the command `requestUI`
with the parameter `url` = `mobilephone:` (Apple's CarPlay accessory interface as remembered; not in this repository or
the knowledge base, which only has the iPhone's `requestUI` to the car when the driver chooses the car's icon). Used for
the controller's TEL key, with "Maintain Bluetooth" unticked and "TEL to CarPlay when BT off" ticked (`cp_tel.c`,
`ui_if_asked`). The package file `carplay.tel-url` (one line) replaces the URL without a new build (an empty file:
`mobilephone:` as without it).

**In the car** (Maintain Bluetooth unticked, CarPlay connected, another app than Phone open in CarPlay):

1. Press TEL on the controller. CarPlay should come to the front with its Phone app. Then:
```
%CAR% "grep -e 'requestUI' -e 'Phone app' /fs/ram3/nbt-aa-native/carplay-*.log"
```
2. If the Phone app did not open, try another URL and press TEL again (then step 1 again):
```
%CAR% "echo mobilephone://recents > /var/opt/hmi/data/rw/NbtAndroidAutoRT/carplay.tel-url"
```
3. Afterwards, remove the file again:
```
%CAR% "rm /var/opt/hmi/data/rw/NbtAndroidAutoRT/carplay.tel-url"
```

**Send back:** the output of step 1 and what CarPlay showed (Phone app? home screen? nothing?).

## nav-key-url

**Unknown:** whether `requestUI` with `maps:` opens the navigation app the driver uses (Waze, Google Maps) or always
Apple Maps. "NAV to CarPlay / Android Auto" (Advanced) sends it on the controller's NAV with CarPlay (`cp_input.c`);
Android Auto gets its NAVIGATION key, which opens its current navigation app. The package file `carplay.nav-url` (one
line) replaces the URL without a new build, e.g. `waze://`.

1. Tick "NAV to CarPlay" in Advanced, open Waze in CarPlay once, go to iDrive's radio, press NAV.
2. If Apple Maps opened instead of Waze:
```
%CAR% "echo waze:// > /var/opt/hmi/data/rw/NbtAndroidAutoRT/carplay.nav-url"
```
3. Press NAV again.

**Send back:** which app opened each time, and:
```
%CAR% "grep NAV /fs/ram3/nbt-aa-native/carplay-*.log"
```

## display-on-values

**Unknown:** the values of CDS `driving.keyPosition` and `hmi.display` (the key / terminal state and the display's).
The plugin keeps the picture in front for 12 s after ANY change of either (the car unlocked, CarPlay up with the
display off, then START: iDrive put its own pages in front, user 2026-12-03), and logs every value.

1. Lock the car and wait until the NBT is off. Unlock, wait for CarPlay, then press START.
2. Afterwards:
```
%CAR% "grep -e CDS -e display /fs/ram3/nbt-aa-plugin.log"
```

**Send back:** the output, and whether CarPlay stayed in front.

## oem-icon

**Unknown:** whether the iPhone shows our car icon and label in CarPlay, and whether pressing it sends `requestUI`
(as ChairPlay's code expects). No picture is committed: nbt_carplay takes, in this order, `carplay.oem-icon.png` in the
package (a PNG, 16..192 px wide and high, at most 200 KB; the payload takes it from `local/carplay.oem-icon.png` when
that exists, installer/make_payload.py), the car's own logo (the NBT's iPod logo,
`/fs/sda0/opt/mm/data/ipodlogo/bmw_310_168.logo`, RGB565 behind an 8-byte header: its round logo cut out and scaled
to 120 x 120 at each start), a plain round icon.

1. Reconnect CarPlay, look for the BMW icon in its dock / home screen.
2. Press the BMW icon in CarPlay's dock / home screen, then:
```
%CAR% "grep -e icon -e requestUI /fs/ram3/nbt-aa-native/carplay-*.log"
```
3. And:
```
%CAR% "grep -e 'car icon' /fs/ram3/nbt-aa-native/knob.log"
```

**Send back:** the outputs, and what happened on screen (iDrive's menu, or favourite 8's action).

## How the answers come back

Paste the outputs into the conversation (or attach the files fetched with `%CAR% "cat ..." > file`), each under the
id of its section.
