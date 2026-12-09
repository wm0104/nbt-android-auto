"""Version-locked, equal-size pure-USB connection speed patch for nbt_carplay (v2026.12.04.13-fbab094a).

Applies 4 verified in-place x86 patches that remove dead USB enumeration / iPod-teardown
waits without touching audio, video, ELF size, segments, imports, or unwind tables:
  1. wait_for() (0x0806AC05): sleep(1) -> usleep(200000) (saves ~2.4s across 3 USB waits)
  2. usb_open() wired usbd_select_config (0x0806BAD8): wait_for(before, 3) -> 0 (saves ~3.06s)
  3. usb_open() wireless bridge usbd_select_config (0x0806BE9A): wait_for(before, 3) -> 0
  4. end_ipod_handlers() (0x0806A891): SIGTERM loop 30x100ms (3.0s) -> 3x100ms (0.3s)

Car-verified on 2013 F30 HU_NBT (1280x480): CarPlay first keyframe 13.91s -> 7.75s
(6.16s / 44% faster), 0 dropped audio frames.
Rejects every other input, including future releases.
"""
import hashlib
import struct

import patch_carplay_dyn_gain

PATCH_NAME = 'usbfast1'
UPSTREAM_SHA256 = patch_carplay_dyn_gain.UPSTREAM_SHA256
VOL3_SHA256 = patch_carplay_dyn_gain.PATCHED_SHA256
VOL3_USBFAST_SHA256 = '81aee7a56839f0a1375f860c41369a0f1e66779870c90442b36d346c1b048485'

BASE = 0x08048000
USLEEP_PLT = 0x08049ED0

WAIT_SLEEP_VA = 0x0806AC05  # movl $1,(%esp); call sleep@plt (12 bytes)
SEL_WIRED_VA = 0x0806BAD8   # mov $3,%edx (5 bytes)
SEL_BRIDGE_VA = 0x0806BE9A  # mov $3,%edx (5 bytes)
IPOD_LOOP_VA = 0x0806A891   # cmpl $0x1d, -0x450(%ebp) (7 bytes)

ORIG_WAIT_SLEEP = bytes.fromhex('c7 04 24 01 00 00 00 e8 ef f2 fd ff')
ORIG_SEL_WAIT3 = bytes.fromhex('ba 03 00 00 00')
ORIG_IPOD_LOOP = bytes.fromhex('83 bd b0 fb ff ff 1d')


def patch_carplay(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    if digest not in (UPSTREAM_SHA256, VOL3_SHA256):
        raise ValueError('Unsupported nbt_carplay: preserve the installed version; do not patch an unknown release')

    out = bytearray(data)

    o1 = WAIT_SLEEP_VA - BASE
    if out[o1:o1 + 12] != ORIG_WAIT_SLEEP:
        raise ValueError('nbt_carplay wait_for sleep(1) instruction mismatch')
    rel_usleep = USLEEP_PLT - (WAIT_SLEEP_VA + 12)
    out[o1:o1 + 12] = bytes.fromhex('c7 04 24') + struct.pack('<I', 200000) + b'\xe8' + struct.pack('<i', rel_usleep)

    o2 = SEL_WIRED_VA - BASE
    if out[o2:o2 + 5] != ORIG_SEL_WAIT3:
        raise ValueError('nbt_carplay wired usbd_select_config wait mismatch')
    out[o2:o2 + 5] = bytes.fromhex('ba 00 00 00 00')

    o3 = SEL_BRIDGE_VA - BASE
    if out[o3:o3 + 5] != ORIG_SEL_WAIT3:
        raise ValueError('nbt_carplay wireless bridge usbd_select_config wait mismatch')
    out[o3:o3 + 5] = bytes.fromhex('ba 00 00 00 00')

    o4 = IPOD_LOOP_VA - BASE
    if out[o4:o4 + 7] != ORIG_IPOD_LOOP:
        raise ValueError('nbt_carplay end_ipod_handlers wait loop mismatch')
    out[o4:o4 + 7] = bytes.fromhex('83 bd b0 fb ff ff 02')

    result = bytes(out)
    if len(result) != len(data):
        raise ValueError('nbt_carplay usbfast1 output size mismatch')
    if digest == VOL3_SHA256 and hashlib.sha256(result).hexdigest() != VOL3_USBFAST_SHA256:
        raise ValueError('nbt_carplay vol3+usbfast1 output checksum mismatch')
    return result
