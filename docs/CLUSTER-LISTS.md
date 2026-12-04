# The instrument cluster's lists (CarPlay call list, track, overlay menu)

nbt_knob (2026-12-03, not car-tested as a whole) sends the instrument cluster lists of its own in the format
iDrive's HMI uses for the steering wheel's lists: the phone list, the call screens, the radio's station list, the
Bluetooth audio track skip list. A test list sent this way showed exactly like the HMI's (car 2026-12-03).

## What it does

**Phone.** Only with "Maintain Bluetooth" unticked (the CarPlay-only call mode) and CarPlay connected: with Bluetooth
on, iDrive's own lists stay.

| When | The cluster shows | Keys |
|---|---|---|
| PHONE without a call | the iPhone's recent calls, names where the iPhone has them ("Favourites before Recent calls" ticked: the favourites first) | roller: move; push or PHONE: call the one in focus; long push: the other list |
| A call rings | name or number, Accept, Reject (as long as it rings) | push: Accept (the hook key) or Reject (iAP2 EndCall) |
| A call dials | name or number, "Dialling number…", Hang up | push: hang up |
| In a call | name, number, Hang up: for 5 s after the call starts, again after a push | push on Hang up: hang up |
| A call ended | name or number, "Call ended", for 3 s | |

The phone's signal bars come from the iPhone's signal strength. With CarPlay in front, iDrive's jump to its
Telephone menu on PHONE is taken off again (BACK, as for the TEL option). "CALL to CarPlay when BT off" is gone; its
checkbox is "Favourites before Recent calls" now (`favourites-first`).

**Track.** CarPlay, with the audio source ours (changed after the first car test, 2026-12-03):

- a push shows the playing title between next (top) and previous (bottom), with the focus on the title;
- in the list, turns move the focus and a push acts on it: next, play / pause, previous;
- it closes 10 s after the last action (a track change can take a while over the network);
- with no list open a turn shows the list with the focus on that direction's arrow (up: next, down: previous) and
  does not skip: a glance at the title; a push on the arrow skips (2026-12-04; until then the turn skipped at once).

The title follows the phone's now playing, with "|| " before it while paused (nothing while playing): CarPlay's (nbt_carplay), or Android Auto's media metadata (the session
writes it to `/fs/ram3/nbt-aa-nowplaying`, patches/nbt-aad-aa_session-media-title.patch; 2026-12-04, not car-tested).
An Android Auto phone that has sent no title yet keeps the old keys: a turn skips, a push plays / pauses. The overlay
menu (a long push) works with both.

**Overlay menu.** A long push (700 ms), any session, the audio source ours:

- "Start average", or while it runs "Average 87 km/h" (a push stops it; nbt_decoder computes it, as before with
  the long push);
- Trip, Vehicle, Hidden, Large: the overlay's mode, marked like the radio's station; a push switches it and keeps it
  for the next session (`panel-at-start`, `decoder.panelsize`, `decoder.panelpage2`);
- "Alt. position: on / off": the Advanced setting `decoder.altoverlay`.

A long push again closes it. The overlay's second page is called "Vehicle" now (was "Car").

**Every list** closes 5 s after the last action (the track list 10 s, the call screens see above).

Without a list from the iPhone the phone list holds "Redial" (iAP2 InitiateCall, redial; car-tested 2026-12-03) and
"Phone app" (CarPlay's Phone app, as the TEL option) and says the list is not available; with a list they are not
shown. Car 2026-12-03: the iPhone answered nothing to the request numbered as remembered from Apple's specification.
It is numbered now as two Audi CarPlay projects send it and got the lists with, Bluetooth off (luka-dev's
mib2q-carplay-rgi and ProManiFest2122's mhi2-k3346-carplay-vc, GPL-3.0; the numbers only): request 1 / 3 / 4 / 6 / 8,
reply 0-2 recent calls (available, entry, count), 5-7 favourites, entries by index over several updates, call type
1 received / 2 dialled / 3 missed. Those projects report empty lists from iOS 26.6-26.7 and full ones from 27.2.
nbt_carplay asks again 10 s after the start unless a list came.

The phone list opens on PHONE's release, as the HMI's own does: opened on the press (first car test) it came before
the HMI's "Connect telephone" and lost. It is sent again 250 ms later, and 3.4 s later as long as the HMI's
notifications have not come (nbt_knob asks for them every 10 s until the HMI answers).

Favourites are shown as "★ name", so the list in front is clear at a glance.

## Known limits

- The HMI still sends its own list for the same keys, about 100 ms after them: "Connect telephone / before using" on
  PHONE, its media list ("CD/DVD not available" with CarPlay's source) on the roller, and closes it 3–4 s later.
  The cluster shows the last list it got, so nbt_knob sends its own again 40 ms after each of the HMI's (it
  subscribes to the HMI's FBlock CA for that). The HMI's list may flash for a moment.
- The roller still reaches the HMI too. With the radio as the source the roller and the overlay menu are iDrive's
  (as the media keys always were); the phone lists and call screens work with any source.
- The text is cut at 25 characters, as the HMI does.
- The cluster's font (car 2026-12-04, one symbol per list): ASCII, very likely Latin-1, and of the symbols tried
  only › ★ ☆ • ·; arrows, media signs, notes, blocks, check marks and hearts show as `?`.
- Recent calls, favourites, dialling and rejecting use iAP2 messages nobody here had used before (InitiateCall,
  EndCall, StartListUpdates / ListUpdate). Their parameters are Apple's as known. Should the iPhone reject the
  identification with them, nbt_carplay sends it again without them (the CarPlay log says so). CarPlay then works as
  before, the phone lists say "not available", and Reject does nothing.

## Protocol

FBlock CA (KombiMiscFkts) instance 00, Status messages from our device to the cluster (0101). Three per list, a new
list id (80..FE here; the HMI counts from 01) for every new content. The exact layout is in
`src/android_auto/knob/kombi_list.hpp`, and its host test compares it byte for byte with the HMI's messages.

| fkt | Name | Content |
|---|---|---|
| C02 | KIListContent | transmission type 1; `00 00 00`, rows `[tag u16][id][content type][format 1][format 2][00 text UTF-16BE 00 00][symbol]`, end row `ff ff [id] ff ff ff 00 00 00 ff` |
| C03 | KIListPosition | `[id][rows u16][marked row u16][focus u16]`, rows 1-based, 0 = none |
| C01 | KIListInfo | `[id][format][phone][signal u16][00 ×6][e3][e4][e5]` |

The formats seen in the traces (2026-12-03):

| List | format | phone / signal | e3 e4 e5 | Rows (content type, format 1/2) |
|---|---|---|---|---|
| Phone list | 08 | 01 / level | 03 01 02 | 02, 00/01 |
| Dialling | 09 | 01 / level | 04 03 02 | 02, 01/01 info lines; 00/01 Hang up |
| Incoming | 09 | 01 / level | 04 02 02 | as above, Accept / Reject selectable |
| Call ended | 09 | 01 / level | 04 01 02 | 02, 01/01 |
| Station list | 01 | 00 / 0 | 03 01 03 | 01, 00/01; the station playing marked in C03 |
| Track skip | 03 | 00 / 0 | 04 04 03 | 03 00/02 symbol 01 (drawn as next), 02 00/01 title, 03 00/01 symbol 02 (previous) |
| Closed | 00 | 00 / level | 00 00 00 | none |

e5 02 / 03 picks the symbol top left (telephone / entertainment). The steering wheel: FBlock 15 instance 02, C30
roller (`80` up, `7e` down, `7f` no step), C31 push (`01` / `00`), 400 PHONE.

## The data (nbt_carplay, `cp_iap2.c`)

| RAM file | Content |
|---|---|
| `/fs/ram3/nbt-cp-call` | `status direction` (CallStateUpdate), number, name |
| `/fs/ram3/nbt-cp-signal` | signal strength 0..5 (CommunicationsUpdate) |
| `/fs/ram3/nbt-cp-recents` | per call, newest first: `i`/`o`/`m`/`?` (received / dialled / missed) TAB number TAB name |
| `/fs/ram3/nbt-cp-favourites` | per favourite: `f` TAB number TAB name |
| `/fs/ram3/nbt-cp-nowplaying` | title, artist, `queue index queue count` |
| `/fs/ram3/nbt-cp-cmd` | from nbt_knob: `dial <number>` (InitiateCall), `end` (EndCall) |
| `/fs/ram3/nbt-aa-avgspeed-now` | from nbt_decoder: the running short-term average speed |

What to look for in the logs: in knob.log, `[Cluster]` lines (each list shown, closed, re-sent over the HMI's, every
push); in the CarPlay log, `identification REJECTED` / `identification again without`, `recent calls:` /
`favourites:` with the first entry's parameters, `signal strength`, `InitiateCall`, `EndCall`.
