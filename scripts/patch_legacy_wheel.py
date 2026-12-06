"""Version-locked, equal-size input compatibility patch for the verified MOST 4.2 car.

The public release uses local i386 regparm calling conventions. No SDK or private
library is redistributed. Reject every other input, including future releases.
See docs/LEGACY-WHEEL.md for the matching C++ change and machine-code validation.
"""
import hashlib
import struct

PATCH_NAME = 'legacy-prev-first-v1'
UPSTREAM_SHA256 = '1b83566324b236174ada4a8f81c3b8142e663ffc088a2a38fc44b6a097d3bf5b'
PATCHED_SHA256 = 'e59ace1b1dcebc2106f0f5f80d9eb7d1d389f78064d235cd89b8b2d372d00dbe'
BASE = 0x8048000
MEDIA_KEY = 0x804b048
WHEEL_LINE = 0x804afdd
UNTIL = 0x806c7f8
FOCUS = 0x806c7ec
CFI_OFFSET = 0x21395
ORIGINAL_CFI = bytes.fromhex('41 0e08 42 8502 0d05 4c 8603 8304 0000')
PATCHED_CFI = bytes.fromhex('47 0e10 8302 8603 5b 0e04 c3 c6 000000')
ORIGINAL_MEDIA_KEY = bytes.fromhex(
    '55 89e5 83ec08 891c24 89742404 89c3 89d6 85c0 741a 89d1 '
    'ba01000000 e874ffffff 89f1 ba00000000 89d8 e866ffffff '
    '8b1c24 8b742404 89ec 5d c3')
ROW_EDITS = (
    # Action string pointers, then symbolRow(format2, symbol) fields.
    (0x8052446, struct.pack('<I', 0x8064cb0), struct.pack('<I', 0x8064cbf)),
    (0x8052632, struct.pack('<I', 0x8064cbf), struct.pack('<I', 0x8064cb0)),
    (0x805249a, b'\x02', b'\x01'), (0x80524a1, b'\x01', b'\x02'),
    (0x8052677, b'\x01', b'\x02'), (0x805267b, b'\x02', b'\x01'),
)


def media_key_code():
    # EAX=key, EDX=label. EBX saves the label, ESI is preserved and the third
    # push stores the key and aligns calls. wheelKeyLine takes EAX/EDX/ECX.
    code = bytearray.fromhex('85 c0 74 00 53 56 50 89 d3 89 d1 31 d2 42')
    def call(address):
        code.extend(b'\xe8' + struct.pack('<i', address-(MEDIA_KEY+len(code)+5)))
    call(WHEEL_LINE)
    code.extend(bytes.fromhex('8b 04 24 89 d9 31 d2'))
    call(WHEEL_LINE)
    # Unsigned key-87 <= 1: only next/previous expire the list. fld1/fistp
    # stores the exact int64 1 without changing the FPU control word or depth.
    code.extend(bytes.fromhex('58 5e 5b 83 e8 57 83 f8 01 77 0f d9 e8 df 3d'))
    code.extend(struct.pack('<I', UNTIL))
    # focus is bounded by kMaxRows=30, so its upper bytes are always zero.
    # Resetting to the middle also handles several arrows in one event batch.
    code.extend(b'\xc6\x05' + struct.pack('<I', FOCUS) + b'\x02\xc3')
    code[3] = len(code)-5  # key 0 returns directly, without restoring unpushed registers.
    assert len(code) <= len(ORIGINAL_MEDIA_KEY)
    return bytes(code).ljust(len(ORIGINAL_MEDIA_KEY), b'\x90')


def patch_knob(data):
    if hashlib.sha256(data).hexdigest() != UPSTREAM_SHA256:
        raise ValueError('Unsupported nbt_knob: preserve the installed version; do not patch an unknown release')
    result = bytearray(data)
    edits = ROW_EDITS + ((MEDIA_KEY, ORIGINAL_MEDIA_KEY, media_key_code()),)
    for address, before, after in edits:
        offset = address-BASE
        if result[offset:offset+len(before)] != before or len(before) != len(after):
            raise ValueError('Legacy wheel instruction mismatch at 0x%x' % address)
        result[offset:offset+len(after)] = after
    if result[CFI_OFFSET:CFI_OFFSET+len(ORIGINAL_CFI)] != ORIGINAL_CFI:
        raise ValueError('Legacy wheel unwind table mismatch')
    result[CFI_OFFSET:CFI_OFFSET+len(ORIGINAL_CFI)] = PATCHED_CFI
    if len(result) != len(data) or hashlib.sha256(result).hexdigest() != PATCHED_SHA256:
        raise ValueError('Legacy wheel output checksum mismatch')
    return bytes(result)
