# NBT CarPlay / Android Auto（中文与早期 NBT 兼容分支）

基于上游 [valinet/nbt-android-auto](https://github.com/valinet/nbt-android-auto)（`v2026.12.04.13-fbab094a`）制作。

> **重要说明：并非所有 NBT 车机都会遇到以下问题。**
> 本分支仅针对**本人实测的早期原厂 NBT 车机**做汉化与兼容修复；如果你的车机直接刷上游原版一切正常，建议直接使用原版。

### 实测车机环境（仅此环境实车验收）
- **主机**：早期宝马 F 系原厂 NBT（QNX 6.5 / MOST 4.2，不适用于 NBT Evo / CIC）
- **车机软件版本**：媒体 `MN-001.036.002` / 电话 `TN-001.036.002`（地图 `Road Map CHINA Next 2012`）
- **验证方式**：有线 iPhone CarPlay（纯 USB，不接 AUX）

### 针对本车遇到并已修复的问题
1. **汉化**：汉化 Windows 安装器与车机菜单
2. **iDrive 旋钮无法控制**：本车接口为 MOST 4.2（原版默认 4.4 失联），已固定兼容 MOST 4.2。
3. **无声 / 收藏抢声音 / 熄火再开无声**：本车无 `0xF6` 主音源，改走 `B8` 兼容音源；插线自动切手机声音、熄火再开自动恢复、拔线还原原车。
4. **方向盘切歌无效与方向相反**：恢复方向盘控制，修正为左上一首、右下一首，滚轮选择并按下执行。
5. **插线不能自动进入 CarPlay**：新插线自动进一次，手动退回原车不抢回，拔线自动回原车。
6. **音量调不到最小 & 原车菜单流畅度优化**：将 30 档柔和音量归零曲线直接内嵌至原装 `nbt_knob`（**0 额外进程、0 第二 MOST 客户端**），中控旋钮与方向盘均可平滑降到彻底 `0` 静音（仅在 CarPlay 生效，不影响原车音源）；同时轻量化后台脚本（开车全程 0 闪存读取）、精简 8 个无用设置项并默认关闭非全液晶仪表箭头与行程轮询。

### 已知说明
- 熄火再开自动恢复手机音源时，可能会有零点几秒原车音乐短暂漏声。
- 未启用 CarPlay 音量条浮窗；原生行程浮窗与仪表英文提示沿用上游程序；Android Auto 与无线方案未在本车单独验收。

### 安装方式
1. 前往 [Releases](../../releases) 下载最新 Windows 中文安装器 `.exe`（需已解锁 NBT SSH）。
2. ENET 网线连车、打开点火开关，填入车机 IP（默认 `169.254.199.99`）和 root 密码，点击 **安装 / 更新**。
3. 重启车机，进入 **互联驾驶 → CarPlay / Android Auto** 即可。

---

# NBT CarPlay / Android Auto

Wired **Android Auto** and **Apple CarPlay** for the **original BMW NBT** head unit (F-series iDrive, 2013–2016,
QNX 6.5 on x86). No adapter and no extra hardware: the phone plugs into the NBT's own USB port, the picture runs
through the car's video path, the sound plays through the car, and the iDrive controller does the rest. Wireless
works too: Android Auto through a wired-to-wireless adapter, CarPlay through a small Linux board on the USB port.

**Not** for NBT Evo, CIC or later iDrive generations.

> **Status:** works daily in the developer's car (BMW F30 with NBT). Other cars, NBT software levels and phones have
> had little or no testing. Read the [disclaimer](#disclaimer) first.

A fork of [JayJay3071/nbt-android-auto](https://github.com/JayJay3071/nbt-android-auto). What it changes:
[docs/FORK-CHANGES.md](docs/FORK-CHANGES.md); per version: [CHANGELOG.md](CHANGELOG.md).

## Features

| | |
|---|---|
| **Android Auto** | Any Android phone over USB, no phone-specific setup |
| **CarPlay** | Any iPhone over USB, authenticated with the car's own Apple chip ([docs/CARPLAY.md](docs/CARPLAY.md)) |
| **Picture** | Full screen and sharp: the phone draws for the 1280×480 display, shown 1:1, up to 60 fps. Decoded on the CPU or by the car's hardware decoder (iDrive setting). Optional split screen mode: 800×480 next to iDrive's split screen ([docs/DECODER.md](docs/DECODER.md)) |
| **iDrive controller** | Turn, tilt, push and BACK control the phone. MENU, MEDIA, COM and OPTION go to iDrive while the phone keeps running; NAV brings it back |
| **Sound over USB** | Music, navigation and system sounds play through the car as their own audio source. Playback on the phone switches to it; choosing another source pauses the phone |
| **Over the radio** | Navigation prompts and voice assistant answers play over the radio (or any other source), which carries on afterwards |
| **Steering wheel** | Roller = next / previous track, push = play / pause on the phone's source. Long press on the voice button = Google Assistant / Siri, short press = BMW voice control |
| **Car microphone** | The voice assistant hears the car's microphones |
| **Calls** | A call in iDrive pauses the phone's music and resumes it afterwards |
| **Night mode** | Android Auto: maps go dark with the headlights on |
| **Trip computer widget** | A small box over the picture with trip and car data; long NAV switches pages or hides it |
| **Parking assistant** | The phone's screen steps aside for park distance control and comes back when it closes |
| **iDrive page** | *ConnectedDrive → CarPlay / Android Auto*: the picture, or the connection status without a phone; OPTION: start at boot, picture and decoder settings, widget size, **Restart service**, **Restart system** |
| **Wireless CarPlay** | Through a small Linux board on the USB port (Radxa ZERO 3W) that brings the Bluetooth and Wi-Fi; picture, sound, controller and microphone as over USB ([docs/WIRELESS-BRIDGE.md](docs/WIRELESS-BRIDGE.md)) |
| **Wireless Android Auto** | With a wired-to-wireless adapter on the USB port (tested: E-Boda AA30) ([docs/WIRELESS.md](docs/WIRELESS.md)) |
| **Recovers by itself** | Unplug and replug, ignition off and on, service restarts: the session comes back without a reboot |

## Known limitations

- Off-the-shelf wired-to-wireless CarPlay adapters do not work: they need a USB role switch the NBT cannot do
  ([docs/WIRELESS.md](docs/WIRELESS.md)). Wireless CarPlay needs the bridge board instead.
- Phone calls: "Maintain Bluetooth" (Advanced, unticked by default since 2026-12-03) ticked keeps them over Bluetooth as
  before; unticked tries CarPlay's calls
  without Bluetooth, through the car's own call audio ([docs/CARPLAY.md](docs/CARPLAY.md); not car-tested yet). Then
  the steering wheel's PHONE key shows the iPhone's recent calls in the instrument cluster, with the call screens
  there too ([docs/CLUSTER-LISTS.md](docs/CLUSTER-LISTS.md); not car-tested).
- After changing the picture mode or the decoder, the picture comes back only after a system restart (the iDrive page
  asks for it).

## Requirements

- BMW with the **original NBT**.
- **SSH root access** to the NBT. The stock NBT does not allow it; it has to be unlocked once, for example with
  FeatureInstaller, or yourself through the debug serial port ([docs/SSH-ACCESS-SERIAL.md](docs/SSH-ACCESS-SERIAL.md)).
- A laptop connected with an **ENET cable** (the NBT usually answers at `169.254.199.99`).
- A USB cable for the phone.

## Install

1. Get the installer from [Releases](../../releases) (Windows .exe, macOS app or the Python version).
2. Connect the ENET cable, ignition on, enter the IP address and root password, click **Install / Update**.
3. Restart iDrive.
4. Plug in the phone and open **ConnectedDrive → CarPlay / Android Auto**.

The installer writes only its own two folders, checks every file it copies, never stores the password and can remove
everything again ([installer/README.md](installer/README.md)).

## Reporting problems

Click **Save diagnostic logs** in the installer and attach the zip to a
[bug report](../../issues/new?template=bug_report.md), with car model, build year, NBT software level and phone model.

## Documentation

| Document | Content |
|---|---|
| [docs/CARPLAY.md](docs/CARPLAY.md) | Wired CarPlay on the NBT: USB, authentication chip, iAP2, AirPlay |
| [docs/WIRELESS.md](docs/WIRELESS.md) | Wireless adapters: what works, what does not and why |
| [docs/WIRELESS-BRIDGE.md](docs/WIRELESS-BRIDGE.md) | Wireless CarPlay through a Radxa ZERO 3W bridge board |
| [docs/DECODER.md](docs/DECODER.md) | Picture path, settings files, hardware decoding, trip computer widget |
| [docs/CLUSTER-LISTS.md](docs/CLUSTER-LISTS.md) | The instrument cluster's lists: CarPlay's calls, the track, the overlay menu |
| [docs/FORK-CHANGES.md](docs/FORK-CHANGES.md) | Controller, steering wheel, audio sources, microphone and iDrive page in detail |
| [docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md) | Development log of the Android Auto USB and TLS bring-up |
| [src/README.md](src/README.md) | Which program on the head unit comes from which source files |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Setting up the QNX 6.5 toolchain, building, working on the car |
| [docs/CAR_INPUTS.md](docs/CAR_INPUTS.md) | Values the code still needs from the car (`CAR-INPUT(...)`), and how to collect them |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | Everyday build, install and debug commands |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |

Everything builds from this repository with one command and the QNX SDP 6.5.0 toolchain: `python scripts/build_all.py`;
`python scripts/build_all.py --install` also installs it on the car and reboots the head unit
([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#building-everything)).

## Credits and license

- Android Auto protocol core and parts of the controller code: **NBT-AAD** by nanaisu
  ([Sq00ky/Supra-iDrive6-Android-Auto](https://github.com/Sq00ky/Supra-iDrive6-Android-Auto)).
- The project this fork is based on: [JayJay3071/nbt-android-auto](https://github.com/JayJay3071/nbt-android-auto).
- The CarPlay USB route follows [xcertplay](https://github.com/shilapi/xcertplay).

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE): free for private and other noncommercial use,
**no commercial use**. CarPlay (`nbt_carplay`), the decoder (`nbt_decoder`) and the other files listed in
[NOTICE.md](NOTICE.md#gplv3-parts) are licensed under the [GNU GPL version 3](LICENSE-GPL-3.0.txt). Third-party
notices (Mbed TLS, FFmpeg, lwIP, Monocypher): [NOTICE.md](NOTICE.md).

Required Notice: Copyright (c) 2026 nanaisu - NBT-AAD (https://github.com/Sq00ky/Supra-iDrive6-Android-Auto)

## Disclaimer

An unofficial hobby project, not affiliated with or endorsed by BMW AG, Apple Inc., Google LLC or Harman. BMW, iDrive,
CarPlay and Android Auto are trademarks of their respective owners.

You modify your head unit **at your own risk**, without any warranty. Install and test while parked, and do not let
the phone distract you while driving.
