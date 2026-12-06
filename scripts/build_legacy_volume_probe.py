"""Build a RAM-only, version-locked observer from the verified release.

Its existing subscription lifecycle is redirected to AudioMaster itself, so
SetAll and ClearAll use the SAME recipient as the live listener. No second
short-lived registrar can accidentally own the volume notifications.
"""
import argparse
import hashlib
from pathlib import Path

from patch_legacy_wheel import UPSTREAM_SHA256, PATCHED_SHA256, patch_knob

BASE = 0x8048000
PROBE_SHA256 = 'caa2104b701d8391980c4f081ba4adb53f14b98fd37d6a0c234b27fcc1a7f8ca'
EDITS = (
    (0x804FA34, '66c745c00e10', '66c745c00f10'),  # destination 100E -> 100F
    (0x804FA3E, 'c645c403', 'c645c420'),          # FBlock 03 -> 20
    # bool set -> control 00 SetAll / 02 ClearAll; keep AL's upper bits clean.
    (0x804FA57, '89f03c0119c0f7d083c002', '89f00fb6c083f00101c090'),
    (0x804FA7E, '8d55e8', '8d55e6'),            # payload end: start + 3, not + 5
)
NOTICE = b'[Source] notification %s for %04X at 100E: %s\n'
VOLUME_NOTICE = b'[Volume] notification %s for %04X at 100F: %s\n'


def build_probe(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest == UPSTREAM_SHA256:
        data = patch_knob(data)
    elif digest != PATCHED_SHA256:
        raise ValueError('Unsupported native release; leave the installed program untouched')
    result = bytearray(data)
    for address, old, new in EDITS:
        old, new = bytes.fromhex(old), bytes.fromhex(new)
        offset = address - BASE
        if len(old) != len(new) or result[offset:offset + len(old)] != old:
            raise ValueError('Observer instruction mismatch at %#x' % address)
        result[offset:offset + len(old)] = new
    result = bytes(result)
    if result.count(b'/fs/ram3/nbt-') != 47 or result.count(NOTICE) != 1:
        raise ValueError('Observer path or notification layout changed')
    result = result.replace(b'/fs/ram3/nbt-', b'/fs/ram3/obs-')
    result = result.replace(NOTICE, VOLUME_NOTICE)
    if len(result) != len(data):
        raise ValueError('Observer must preserve ELF layout')
    if hashlib.sha256(result).hexdigest() != PROBE_SHA256:
        raise ValueError('Observer output checksum mismatch')
    return result


def main():
    parser = argparse.ArgumentParser(description='仅在电脑生成旧版主机音量观察程序，不连接车机。')
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error('输出不能覆盖输入程序')
    output = build_probe(args.input.read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(output)
    print(hashlib.sha256(output).hexdigest())


if __name__ == '__main__':
    main()
