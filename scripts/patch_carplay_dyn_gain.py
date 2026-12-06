"""Version-locked, equal-size dynamic audio attenuation patch for nbt_carplay (v2026.12.04.13-fbab094a).

Reads 1-byte attenuation `atten` (0..255) live from `g_cs->reserved[0]` (/dev/shmem/nbt-cp-call + 0x18):
  - atten == 0 (or g_cs == NULL): 100% original full volume (no rounding, zero loss of max volume)
  - 1 <= atten <= 254: scales both clamped stereo channels by (255 - atten) / 256
  - atten == 255: gain = 0 -> exact 0 digital silence

All edits stay strictly inside mix_main() (0x08056469..0x080564a4 plus its two dead 14-byte
alignment NOP blocks at 0x08056512..0x08056520 and 0x08056552..0x08056560).
Zero change to ELF size, segments, addresses, imports, or unwind tables.
Rejects every other input, including future releases.
"""
import hashlib
import struct

PATCH_NAME = 'legacy-b8-dyngain-v1'
UPSTREAM_SHA256 = '8822a7858b94dddc2328505ccf3fa9faa21b25a1a31e9dd5daf254754b6ab08f'
PATCHED_SHA256 = 'e01a47e92eb87c15ee13a8066fb3033aea7d675bc512a217d6691b06295b4e60'

BASE = 0x08048000
G_CS_VA = 0x08230E98
MAIN_VA = 0x08056469
MAIN_END = 0x080564A4
PAD1_VA = 0x08056512
PAD2_VA = 0x08056552

ORIG_MAIN = bytes.fromhex(
    '81fa0080ffff 7d05 ba0080ffff'
    '3d0080ffff 7d05 b80080ffff'
    '81faff7f0000 7e05 baff7f0000'
    '3dff7f0000 6689149f 7e05 b8ff7f0000 6689449f02'
)
ORIG_PAD1 = bytes.fromhex('8db42600000000 8dbc2700000000')
ORIG_PAD2 = bytes.fromhex('8db42600000000 8dbc2700000000')


def build_blocks():
    # --- Main block (59 bytes at 0x08056469..0x080564a4) ---
    main = bytearray()
    main += b'\xb9' + struct.pack('<i', -32768)            # mov ecx, -32768 (5)
    main += bytes.fromhex('39 ca 7d 02 89 ca')             # cmp edx,ecx; jge +2; mov edx,ecx (6)
    main += bytes.fromhex('39 c8 7d 02 89 c8')             # cmp eax,ecx; jge +2; mov eax,ecx (6)
    main += bytes.fromhex('f7 d1')                         # not ecx -> 0x00007fff (2)
    main += bytes.fromhex('39 ca 7e 02 89 ca')             # cmp edx,ecx; jle +2; mov edx,ecx (6)
    main += bytes.fromhex('39 c8 7e 02 89 c8')             # cmp eax,ecx; jle +2; mov eax,ecx (6)
    assert len(main) == 31

    store_va = MAIN_END - 9  # 0x0805649b (4 + 5 bytes for stereo store)

    # Load g_cs -> reserved[0] byte (atten 0..255)
    main += b'\x8b\x0d' + struct.pack('<I', G_CS_VA)       # mov ecx, [g_cs] (6)
    jecxz1_next = MAIN_VA + len(main) + 2
    main += bytes([0xE3, (store_va - jecxz1_next) & 0xFF]) # jecxz store_va (2)
    main += bytes.fromhex('0f b6 49 18')                   # movzx ecx, byte [ecx + 0x18] (4)
    jecxz2_next = MAIN_VA + len(main) + 2
    main += bytes([0xE3, (store_va - jecxz2_next) & 0xFF]) # jecxz store_va (2)
    main += bytes.fromhex('f6 d1')                         # not cl -> gain = 255 - atten (2)
    jmp1_next = MAIN_VA + len(main) + 2
    rel_pad1 = PAD1_VA - jmp1_next
    assert -128 <= rel_pad1 <= 127
    main += bytes([0xEB, rel_pad1 & 0xFF])                 # jmp PAD1_VA (2)
    while MAIN_VA + len(main) < store_va:
        main += b'\x90'
    assert MAIN_VA + len(main) == store_va
    main += bytes.fromhex('66 89 14 9f')                   # mov word [edi + ebx*4], dx (4)
    main += bytes.fromhex('66 89 44 9f 02')                # mov word [edi + ebx*4 + 2], ax (5)
    assert len(main) == 59

    # --- Pad1 block (14 bytes at 0x08056512..0x08056520) ---
    pad1 = bytearray()
    pad1 += bytes.fromhex('0f af d1 c1 fa 08')             # imul edx, ecx; sar edx, 8 (6)
    pad1 += bytes.fromhex('0f af c1 c1 f8 08')             # imul eax, ecx; sar eax, 8 (6)
    rel_pad2 = PAD2_VA - (PAD1_VA + len(pad1) + 2)
    assert -128 <= rel_pad2 <= 127
    pad1 += bytes([0xEB, rel_pad2 & 0xFF])                 # jmp PAD2_VA (2)
    assert len(pad1) == 14

    # --- Pad2 block (14 bytes at 0x08056552..0x08056560) ---
    pad2 = bytearray()
    pad2 += bytes.fromhex('66 89 14 9f')                   # mov word [edi + ebx*4], dx (4)
    pad2 += bytes.fromhex('66 89 44 9f 02')                # mov word [edi + ebx*4 + 2], ax (5)
    rel_back = MAIN_END - (PAD2_VA + len(pad2) + 5)
    pad2 += b'\xe9' + struct.pack('<i', rel_back)          # jmp rel32 MAIN_END (5)
    assert len(pad2) == 14

    return bytes(main), bytes(pad1), bytes(pad2)


def patch_carplay(data: bytes) -> bytes:
    if hashlib.sha256(data).hexdigest() != UPSTREAM_SHA256:
        raise ValueError('Unsupported nbt_carplay: preserve the installed version; do not patch an unknown release')
    o_main = MAIN_VA - BASE
    o_pad1 = PAD1_VA - BASE
    o_pad2 = PAD2_VA - BASE
    if data[o_main:o_main + len(ORIG_MAIN)] != ORIG_MAIN:
        raise ValueError('nbt_carplay ORIG_MAIN instruction mismatch')
    if data[o_pad1:o_pad1 + len(ORIG_PAD1)] != ORIG_PAD1:
        raise ValueError('nbt_carplay ORIG_PAD1 instruction mismatch')
    if data[o_pad2:o_pad2 + len(ORIG_PAD2)] != ORIG_PAD2:
        raise ValueError('nbt_carplay ORIG_PAD2 instruction mismatch')
    main, pad1, pad2 = build_blocks()
    out = bytearray(data)
    out[o_main:o_main + len(main)] = main
    out[o_pad1:o_pad1 + len(pad1)] = pad1
    out[o_pad2:o_pad2 + len(pad2)] = pad2
    result = bytes(out)
    if len(result) != len(data) or hashlib.sha256(result).hexdigest() != PATCHED_SHA256:
        raise ValueError('nbt_carplay dynamic-gain output checksum mismatch')
    return result
