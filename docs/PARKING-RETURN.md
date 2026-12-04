# The parking screen over CarPlay / Android Auto: why iDrive did not leave it

Until 2026-12-04, when the parking screen (PDC / park assist) came up over our page and was switched off with its
button, iDrive stayed on its inactive parking screen instead of returning. Over iDrive's own pages it returned to the
page before. On that inactive screen iDrive took no focus event of ours; only a controller key got it off (the
plugin's workaround until then: MENU, then our page again). This is what HmiMain3D does (analysed 2026-12-04, x86
build in the car, addresses of that build), and how it was resolved.

## What happens

1. **The parking screen is a "macro application"** (application 10; side view 11, night vision 12), opened and
   closed by `CMacroKeysController` (`hmihome/legacycode/CMacroKeysController.cpp`) on the parking activation
   mode: "activating parking macro app", "closing macro AppParking" (0x81c95f4). Both go through
   `CHmiApplicationManager::activateMacroApplication(app, open)` (vtable slot 6, 0x80b64a8).
2. **Opening it saves the application to return to**: the active application at that moment, unless it is a macro
   application itself, goes into a global (0x98bf47c).
3. **Closing it returns there**, but not the same way for every application:
   - 0 or 14: state 0x35a;
   - **1 and 2 (multimedia, radio: the entertainment applications)**: the return is aligned with the current
     audio source, then `CHmiBestStateService` is asked for the screen that belongs to that source. With one, the
     application is activated there. Without one ("No BestStateProvider for [EAudioSource] %d registered",
     `lib/hmientertainment/CHmiBestStateService.cpp`), the entertainment selection (state 0xe6a / 0xe6b) is meant to
     come instead;
   - any other application: that application is activated again, on its last page.
4. **Our plugin was `applicationType="Multimedia"`** (`src/idrive/NbtAndroidAuto.xml`), so while our page was up,
   iDrive counted the multimedia application as active, and the return after the parking screen was the screen of
   the **current audio source**. Ours is **f6** (Android Auto / CarPlay sound into io-amp `input_stereo_1`, since
   2026-11-18), a source without a screen of its own in the front HMI (as far as known a rear-seat source). There was
   nothing to return to: the parking screen stayed.

The project's history agrees: on 2026-11-17, with AUX (`bb`) as our source, iDrive "returned to its last screen"
after the parking screen; from 2026-11-18 on (f6) it stayed on its inactive parking screen.

Screens of audio sources are registered by `CBestStateProviderAbstract` subclasses: `CMultimediaActivityBTAS`
(Bluetooth audio), `CMultimediaActivityWLAN`, `CMultimediaA4AService` (BMW's phone apps' audio over its own
protocol, with the remote app's page as the player), `CMultimediaOEService`, `CMultimediaDriveHUService`. A
plugin cannot register one.

## Application types

The type names are not in HmiMain3D's code; they come from its generation rules (`hmigen_generationrules.pbg` on the
car: field 6 the `applicationType`, field 3 the application). This NBT knows no "Custom" type and none of the
placement attributes NBT-AAD uses with it (`insertStateID`, `insertAfterFocusID`, `entryButtonFocusID` are NBT EVO's).

| applicationType | Application | Entry |
|---|---|---|
| Multimedia | 1 | Multimedia menu |
| Radio | 2 | |
| Phone | 3 | |
| Navigation | 4 | |
| Addressbook | 6 | |
| OnlineServices, OnlineServicesBON, TerminalUI | 7 | ConnectedDrive menu (OnlineServices; TerminalUI: no entry) |
| VehicleInformation | 8 | |
| Settings, ServiceMenu, DebugApplication, Settings__SpecialVehicle | 9 | |
| CarSharing | 16 | |

## Car results (2026-12-04, `nbt_hmi_peek`)

- **Multimedia**: the parking screen saves 1; after it iDrive stays on the inactive parking screen.
- **TerminalUI**: saves 7; after it iDrive comes back into our app (page 10), but the entry is not shown anywhere.
- **OnlineServices**: the entry is in the ConnectedDrive menu, and the return works as with TerminalUI.

## The resolution

Since 2026-12-04 the plugin is `applicationType="OnlineServices"`: the entry is under **ConnectedDrive**, and after
the parking screen iDrive activates our app again by itself. It opened page 10 (the entry's page, the menu then), not
the hold page, and the plugin held from there (car 2026-12-04: CarPlay back 0.6 s after the off). Since then the
entry's page is the hold page itself (the menu page is gone), so iDrive's return is expected to land on the picture
directly; the plugin logs whether it came within 6 s of the off. When iDrive gives the hold page the focus back by
itself before the off, the plugin shows the picture again at the off. The MENU workaround is
gone, and so is the phone button's MENU before the show request (the show request alone, as from anywhere in our app).

## Checking it in the car

`nbt_hmi_peek` (in the package) reads the saved application from the running HmiMain3D through `/proc/<pid>/as`,
read only, after checking that the HMI is the analysed build: 7 is expected while the parking screen is up. The
plugin's log: `parking assistant off: ...` and `after the parking assistant: ...` lines.
