"""Build a version-locked, RAM-isolated MOST volume-key observer (nbt_vol_watch).

Based on the verified v2026.12.04.13-fbab094a nbt_knob (upstream or wheel1-patched):
  - Redirects sourceNotification() from 100E 03/00 fkt=C03 to 3002 15/0C fkt=C01
    (center-console volume rotary knob), preserving the native SetFunction (0x01) /
    ClearAll (0x02) notification lifecycle on connect and exit.
  - Isolates all 47 /fs/ram3/nbt- paths to /fs/ram3/vol- so it never touches live
    nbt_knob/audio-owner/display-owner shared state files.
  - Preserves exact ELF size, segments, and unwind tables.
"""
import hashlib

from patch_legacy_wheel import UPSTREAM_SHA256, PATCHED_SHA256, patch_knob

WATCH_SHA256 = '6d4d19927ae7ccd7380a903c0b95b01b4d9f0d2b281b297649bd63a809ce074c'
BASE = 0x8048000
EDITS = (
    (0x804FA34, '66c745c00e10', '66c745c00230'),  # dst: 0x100E -> 0x3002
    (0x804FA3E, 'c645c403',     'c645c415'),      # fblock: 0x03 -> 0x15
    (0x804FA42, 'c645c500',     'c645c50c'),      # inst: 0x00 -> 0x0C
    (0x804FA66, 'c645e703',     'c645e701'),      # payload fkt_lo: 0x03 -> 0x01 (0x0C01)
)
OLD_NOTICE = b'[Source] notification %s for %04X at 100E: %s\n'
NEW_NOTICE = b'[VolObs] notification %s for %04X at 3002: %s\n'
assert len(OLD_NOTICE) == len(NEW_NOTICE)


def build_vol_watch(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    if digest == UPSTREAM_SHA256:
        data = patch_knob(data)
    elif digest != PATCHED_SHA256:
        raise ValueError(f'Unsupported nbt_knob input sha256: {digest}')

    result = bytearray(data)
    for addr, old_hex, new_hex in EDITS:
        old_b, new_b = bytes.fromhex(old_hex), bytes.fromhex(new_hex)
        off = addr - BASE
        if len(old_b) != len(new_b) or result[off:off + len(old_b)] != old_b:
            raise ValueError(f'Instruction mismatch at {hex(addr)}')
        result[off:off + len(new_b)] = new_b

    out = bytes(result)
    if out.count(b'/fs/ram3/nbt-') != 47 or out.count(OLD_NOTICE) != 1:
        raise ValueError('Unexpected path/notice count in nbt_knob')
    out = out.replace(b'/fs/ram3/nbt-', b'/fs/ram3/vol-')
    out = out.replace(OLD_NOTICE, NEW_NOTICE)
    if len(out) != len(data) or hashlib.sha256(out).hexdigest() != WATCH_SHA256:
        raise ValueError('nbt_vol_watch output checksum mismatch')
    return out
