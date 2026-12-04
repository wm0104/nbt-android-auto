# Development guide

This page explains how the pieces are built and how to work on the car safely. **One command builds every program of
the installed package** with the QNX SDP 6.5.0 toolchain on your PC: `python scripts/build_all.py`, and with
`--install` it also installs it on the car and reboots the head unit (see [Building everything](#building-everything)).
Built from this repository, the programs are byte-identical to the ones in installer 2026.11.10.2 (details below).

## What you need

- A Windows PC with Python 3.8+. Git is not needed: the build fetches its own (MinGit).
- The **QNX SDP 6.5.0** toolchain for Windows hosts and its license, see [The local folder](#the-local-folder).
- An NBT with SSH root access. Two libraries have to be copied **from your own NBT** for linking the plugin. They are
  BMW software: never commit or publish them.

Private files belong in `local\` and build output in `build\`; both are ignored by git.

## The local folder

`python scripts\build_all.py` checks these first; all are required. When one is missing, it prints the list (green
check: there, red cross: missing) and stops. CI takes the same files from `local.7z`, see
[Building on GitHub](#building-on-github).

| In `local\` | What |
|---|---|
| `QNX650\` | the QNX SDP 6.5.0 toolchain, unless it is installed in `C:\QNX650` |
| `qnxconfig\` | its license, unless it is installed in `C:\Program Files (x86)\QNX Software Systems` |
| `hmi-libs\libAppFramework.A.so`, `hmi-libs\libCoreFramework.A.so` | the two HMI libraries from your car |
| `pem\cert.pem`, `pem\key.pem`, `pem\ca.pem` | the Android Auto TLS identity, for the installer payload |
| `password.txt` | the car's SSH password, for `--install` |

Set the SSH shortcut of [WORKFLOW.md](WORKFLOW.md#ssh-shortcut) (`%CAR%`) for the commands below, and run them in
`cmd` in the repository folder.

### The toolchain: `C:\QNX650` or `QNX650\`

1. Download [QNXSDP65.7z](https://archive.org/download/qnxsdp-65.7z/QNXSDP65.7z) and unpack it: it holds an ISO.
2. Open the ISO and run `qnxsdp-6.5.0-x86-201007091524-win32.exe`.
3. Install to `C:\QNX650`.
4. At the end the wizard may hang on a blank page: the toolchain is installed by then, close the wizard.

The build finds it in this order: the folder named in the variable `NBT_QNX650`, then `C:\QNX650`, then
`local\QNX650` (a copy of the installed folder, e.g. on a PC without the installer, and in CI):
```
robocopy C:\QNX650 local\QNX650 /E
```

### Its license: installed or `qnxconfig\`

The installer puts the license into `C:\Program Files (x86)\QNX Software Systems\license\`. `qcc` stops with "license
check failed" without it. The build finds it in this order: the folder named in `QNX_CONFIGURATION` (the folder that
contains `license\`), then `C:\Program Files (x86)\QNX Software Systems`, then `local\qnxconfig` (a copy):
```
robocopy "C:\Program Files (x86)\QNX Software Systems" local\qnxconfig /E
```

### `hmi-libs\`: the two HMI libraries from your car

1. Check that they are where the HMI loads them from:
```
%CAR% "ls -l /opt/hmi/lib/libAppFramework.A.so /opt/hmi/lib/libCoreFramework.A.so"
```
2. Make the folder:
```
mkdir local\hmi-libs
```
3. Copy both (read only on the car):
```
%CAR% "cat /opt/hmi/lib/libAppFramework.A.so" > local\hmi-libs\libAppFramework.A.so
```
```
%CAR% "cat /opt/hmi/lib/libCoreFramework.A.so" > local\hmi-libs\libCoreFramework.A.so
```

### `pem\`: the Android Auto identity

The three files are in `payload/rt/` of an official release of the project this fork is based on, e.g.
[NBT-AndroidAuto-Python-2026.11.28.zip](https://github.com/JayJay3071/nbt-android-auto/releases/download/v2026.11.28/NBT-AndroidAuto-Python-2026.11.28.zip)
from [JayJay3071/nbt-android-auto](https://github.com/JayJay3071/nbt-android-auto/releases).

1. Download it:
```
curl -L -o local\jayjay.zip https://github.com/JayJay3071/nbt-android-auto/releases/download/v2026.11.28/NBT-AndroidAuto-Python-2026.11.28.zip
```
2. Make the folder:
```
mkdir local\pem
```
3. Take the three files out of it:
```
tar -xf local\jayjay.zip -C local\pem --strip-components=3 NBT-AndroidAuto-Python-2026.11.28/payload/rt/cert.pem NBT-AndroidAuto-Python-2026.11.28/payload/rt/key.pem NBT-AndroidAuto-Python-2026.11.28/payload/rt/ca.pem
```

### `password.txt`: the car's SSH password

For `--install`, which installs on the car without asking. The first line is the root password, usually `ts&SK412`:
```
echo ts^&SK412>local\password.txt
```

### Fetched by the build itself

Once, into `local\`: NBT-AAD at commit 41975f2 (`reference-nbt-aad\`; keep it unmodified, the build applies our
changes to a copy), Mbed TLS, FFmpeg (its compiled libraries are kept in `ffmpeg-lib-<key>\` and reused), yasm, the
CarPlay libraries, and MinGit 2.56.1 (`mingit-2.56.1\`: Git for Windows' portable build, used for every git call of
the build). All are pinned and checked (commit, SHA-256); nothing is installed. yasm (`yasm-1.3.0-win64.exe`) needs the
Visual C++ 2010 x64 runtime (`MSVCR100.dll`); without it the build stops with that message instead of building
`nbt_decoder` (the GitHub workflow installs it with `choco install vcredist2010`).

To compile something by hand, in `cmd` (the same variables the build sets; with the toolchain in `C:\QNX650` and the
license where the installer puts it):
```
set QNX_HOST=C:\QNX650\host\win32\x86
```
```
set QNX_TARGET=C:\QNX650\target\qnx6
```
```
set QNX_CONFIGURATION=C:\Program Files (x86)\QNX Software Systems
```
```
set PATH=%QNX_HOST%\usr\bin;%PATH%
```
```
qcc -V4.4.2,gcc_ntox86 -O2 -Wall -Wextra src\hello_nbt.c -o hello_nbt
```

## Building on GitHub

`.github/workflows/build.yml` builds everything on each push on a GitHub-hosted Windows runner and uploads the
programs, the plugin resources and the build log as an artifact (the run's page, "Artifacts"). The runner fills
`local/` from one encrypted archive, `local.7z`, and runs `scripts/build_all.py`, as on a PC.

`local.7z` holds the files of [The local folder](#the-local-folder) (not in the repository; at the top of the
archive or in one folder): `QNX650\`, `qnxconfig\`, `hmi-libs\`, `pem\` and `password.txt`. An installed toolchain and license are copied into `local\` first (the `robocopy` lines
above). Packed in `local\` with 7-Zip into `local.7z` next to it (ignored by git), AES-encrypted, file names hidden too
(`-mhe=on`; `-p` asks for the password):

```
cd local
```
```
"C:\Program Files\7-Zip\7z.exe" a -mhe=on -p ..\local.7z QNX650 qnxconfig hmi-libs pem password.txt
```

Upload it where the runner can download it, e.g. as an asset of a release. To use it on a PC: extract it into
`local\` in the repository folder (7-Zip: "Extract to local\"). Repository secrets (Settings > Secrets and variables >
Actions > Secrets):

| Name | Value |
|---|---|
| `VM_ARCHIVE_URL` | where `local.7z` is downloaded from (the name is from when it held a VM disk) |
| `RES_7Z_PASSWORD` | its password |

On the default branch the workflow also publishes a release `v<date>.<run number>-<first 8 characters of the commit>`:
the Windows installer `NBT-AndroidAuto-Installer-<version>.exe` (one file, the payload inside; built with
`installer/build_windows.ps1`), the Python installer (`nbt_aa_installer.py`, `requirements.txt`, its README and
the `payload/` made by `installer/make_payload.py --built`) as one ZIP, and `SHA256SUMS.txt`. The description links every commit since the previous release of the workflow.
GitHub adds the source archives to every release itself.

The workflow runs on pushes and by hand ("Run workflow"), never for pull requests, so other people's code never gets
the secrets.

## Building everything

Which program is built from which files: [src/README.md](../src/README.md).

Once: fill [the local folder](#the-local-folder). Then, with the laptop on the car's ENET cable and the ignition on,
build, install on the car and reboot the head unit in one command:

```
python scripts\build_all.py --install
```

It logs in to the head unit first (root, the password from `local\password.txt`), so a wrong password or a missing
cable stops it before the build; then it builds, makes the payload, installs it as the installer does (files with the
same content are not written again) and reboots the head unit with `nbt_reset` (UDS 11 01 through the gateway). It needs paramiko 3.x
(`pip install "paramiko>=3.4,<4"`). `--car <ip>`: another head unit address (default `169.254.199.99`); `--force`:
write every file, also the unchanged ones.

Only build (no car needed):

```
python scripts\build_all.py
```

`--compare installer\payload` compares the result with an installer payload (for example unpacked from a release
ZIP); `--version` sets the payload's version (default: today's date); `-j N` runs N compilers at once (default: one per
CPU). It prints how long each part took and leaves:

- `build/qnx-build-<time>/programs/` - all programs for the head unit, plus `boot.sh` / `restart.sh`
- `build/qnx-build-<time>/plugin-resources/` - plugin XML, manifest and the text/image ZIPs
- `build/qnx-build-<time>/build.log` - every compiler command and its output, with the comparison table
- `build/qnx-build-<time>/work/` - the sources as they were compiled
- `installer/payload/` - the installer payload, with the three `.pem` files in `local\pem\`

### Testing the menus in the BMW NBT Emulator

[BMW-NBT-Emulator](https://github.com/DAviS0d/BMW-NBT-Emulator) runs the original NBT firmware in QEMU on Windows.
With `--emulator <its folder>`, `build_all.py` puts the iDrive plugin into a copy of its native-profile image and
starts it, so the menu entry, the page, the settings and the focus handling can be tried without a car:

```
python scripts\build_all.py --emulator D:\BMW-NBT-Emulator
```

Or set the folder once (`set NBT_EMULATOR=D:\BMW-NBT-Emulator`) and pass `--emulator` alone. It works together with
`--install`.

- The emulator has to be cloned with Git LFS (its image is otherwise a 134-byte pointer) and to have run once from
  its own `RUN_NBT.cmd` (which installs its Python requirements). Close it before building: a running emulator stops
  the deploy.
- Only the plugin goes in: the emulator has no USB, no network and no car, so the service programs are not included
  and the page shows no phone session.
- Nothing in the emulator's folder is changed (its license, PolyForm Strict, forbids that): its own tools build the
  copy into `local\emulator\native_aa.ifs`, and its viewer is started with that image. Don't publish the image.
- 45 s after the HMI starts, the plugin's log (`/fs/ram3/nbt-aa-plugin.log`) and the HMI's trace file are copied
  into the run's `serial_com1.log` (newest `work\graphics-port\hmi-runner\runs\run-*` folder of the emulator),
  between `NBT_AA_PLUGIN_LOG_BEGIN` / `NBT_AA_PLUGIN_LOG_END` and `NBT_OTF_DUMP_BEGIN` / `NBT_OTF_DUMP_END`.
- The HMI loads the plugin late: the entry shows up under ConnectedDrive only about 2 minutes after the start (about 90 s
  of the emulator's guest time, whose clock runs slower than real time). Wait before browsing for it.
- The emulator runs NBT software `003_009_004`; the plugin is linked against your car's HMI libraries.

What `build_all.py` puts together and `scripts/build_qnx.py` compiles:

| Step | What |
|---|---|
| Mbed TLS 3.6.7 | release archive + `scripts/mbedtls_legacy_time.py` (old phone certificate dates) + QNX config (no AES-NI/ASM/PadLock), static libraries |
| NBT-AAD core `libnbt_aa_core.a` | upstream `milestone-7/src` + `scripts/aa_session_overlay.py` + `patches/*.patch` + our `aa_cryptor_mbedtls.cpp` (Mbed TLS instead of OpenSSL) |
| `oneplus_native` | `oneplus_aoa.c` (`-DNBT_AA_TLS_HANDSHAKE -DNBT_AA_CAPTURE`), `aa_video_capture.cpp`, `tls_usb_probe.cpp` + core + Mbed TLS, `-lsocket -lm -lusbdi` |
| `native_service`, `decode_runner` | C, `-O2` |
| `fifo_http`, `accessory_window` | C, no optimisation (as shipped) |
| `nbt_knob`, `nbt_hwvideo`, `nbt_cluster` | C++ `-O1`, with the MOST/DSI client from `knob/ref/` |
| `libNbtAndroidAuto.so` | C++ shared library without exceptions/RTTI, linked against the two HMI libraries |

**Verified on 2026-11-11** against installer 2026.11.10.2: `native_service`, `decode_runner`, `fifo_http`,
`accessory_window`, `nbt_knob`, `nbt_cluster` and `libNbtAndroidAuto.so` are byte-identical, `oneplus_native` is
identical apart from the symbol table (file names). `nbt_hwvideo` differs on purpose: the source has one more
read-only diagnostic option (`--registry-all`, 2026-11-08) than the shipped program.

## Installer and release

1. `build_all.py` runs `python installer/make_payload.py <version> --built build/qnx-build-<time> --pem-dir local/pem`
   itself (with the three PEM files): it collects everything into `installer/payload/` and writes `manifest.json` with SHA-256 per file. The PEM files are
   the public NBT-AAD head-unit identity; take them from `rt/` of a release payload. (Without `--built` the script
   uses the original developer's private build folders.)
2. `installer/build_windows.ps1` builds the Windows .exe, `installer/build_mac.sh` the macOS app (on a Mac).
   paramiko must stay below 4 (the NBT only offers `ssh-rsa`).
3. Test against the VM first: the installer has hidden options `--key <ssh key>` and `--root <test dir>` to install
   below a test folder instead of the system. Then test on a car.

Release assets: the Windows .exe, the Python package ZIP (installer + payload), and SHA-256 sums.

The older test scripts `scripts/Test-QnxTls.py`, `Test-AndroidAutoCore.py` and `Test-AndroidAutoSession.py` still run
the offline TLS and protocol tests (simulated phone) in the VM.

## Working on the car

`tools/nbt_ssh_session.py` keeps one SSH session open (you type the root password in your own terminal; it is never
stored) and `tools/nbt_request.py` sends single commands or scripts through it:

```sh
python tools/nbt_ssh_session.py
python tools/nbt_request.py "tr -d '\015' | sh -s list" --input-file scripts/car-dev-leftovers.sh
```

Pin the NBT host key in `local/nbt_known_hosts` first. The NBT shell lacks many tools (`head`, `printf`, `env`,
`which`); use `sed Nq`, `echo`, `ls -R`. Logs: `sloginfo`, `/fs/ram3/nbt-aa-boot.log`, the package `logs/` folder.

### Safety rules (learned the hard way)

- **Never stop or restart stock processes** such as `io-nme` or `HmiMain3D`. Stop only your own processes, with SIGTERM.
- **Do not revive the WAL sprite overlay** (`experiments/wal-overlay/`): unpaced sprite uploads deadlocked the
  `WalServer` and crashed the NVIDIA driver, which restarted the head unit. Paced ones too: the trip computer box as a
  sprite (one upload a second) ended in a Fifo Parse Error on WalServer's channel (2026-11-26). The box is now
  libnmsdk's subpicture (`docs/DECODER.md`).
- **No standalone EGL experiments** on the car; one crashed it. Never copy VM-only libraries to the car.
- Write files as `.tmp`, compare, then rename. Do not blindly repeat a command whose result is unknown.
- Test new things in RAM (`/fs/ram3/...`) first; it is gone after a restart.
- If the head unit hangs: hold the power button for about 30 s to restart the iDrive.

## Open topics

See [CONTRIBUTING.md](../CONTRIBUTING.md#where-help-is-needed).
