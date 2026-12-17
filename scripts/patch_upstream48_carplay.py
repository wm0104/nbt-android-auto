"""Version-locked, equal-size legacy compatibility & speed patches for upstream v2026.12.14.48 nbt_carplay.

Supports two independent, composable in-place x86 patches without altering ELF size,
segments, imports, or unwind tables:
  1. dyn_gain (legacy B8 30-step volume-to-zero):
     Hooks mix_main() entry (0x08057b79) using 3 dead NOP alignment caves inside mix_main
     (0x08057ba2, 0x08057c03, 0x08057e92) to read 1-byte attenuation `atten` (0..255) from
     `g_cs->reserved[0]` (/dev/shmem/nbt-cp-call + 0x18) and scale g_gain_q12 before lim_process:
       - atten == 0 (or g_cs == NULL): 100% original g_gain_q12 untouched (exact bypass)
       - 1 <= atten <= 254: scales g_gain_q12 by (255 - atten) / 256 (click-free via lim_process)
       - atten == 255: gain_q12 = 0 -> exact 0 digital silence
  2. usbfast (pure USB connection speedup, ~6s faster):
     Applies the 4 car-verified USB/iPod wait reductions without touching audio or video:
       - wait_for() (0x0806f7f5): sleep(1) -> usleep(200000)
       - usb_open() wired usbd_select_config (0x0807083a): wait_for(before, 3) -> 0
       - usb_open() wireless bridge usbd_select_config (0x08070d61): wait_for(before, 3) -> 0
       - end_ipod_handlers() (0x0806f201): SIGTERM loop 30x100ms -> 3x100ms

Rejects every other input binary.
"""
import hashlib
import struct

UPSTREAM48_CARPLAY_SHA256 = '850e6bdd3de1573446a9882b3d04a465f8c7aad1ee5237ea8fa06d1dca7d38b2'

BASE = 0x08048000

# --- dyn_gain anchors in v2026.12.14.48 nbt_carplay ---
G_GAIN_Q12_VA = 0x08222B50
G_CS_VA = 0x0823A3D0
HOOK_VA = 0x08057B79        # mov 0x8222b50, %eax (5 bytes)
CAVE1_VA = 0x08057BA2       # 14 bytes dead alignment NOPs
CAVE2_VA = 0x08057C03       # 13 bytes dead NOPs
CAVE3_VA = 0x08057E92       # 14 bytes dead alignment NOPs

ORIG_HOOK = bytes.fromhex('a1 50 2b 22 08')
ORIG_CAVE1 = bytes.fromhex('8d b4 26 00 00 00 00 8d bc 27 00 00 00 00')
ORIG_CAVE2 = b'\x90' * 13
ORIG_CAVE3 = bytes.fromhex('8d b4 26 00 00 00 00 8d bc 27 00 00 00 00')

# --- usbfast1 anchors in v2026.12.14.48 nbt_carplay ---
USLEEP_PLT = 0x08049F1C
WAIT_SLEEP_VA = 0x0806F7F5  # movl $1,(%esp); call sleep@plt (12 bytes)
SEL_WIRED_VA = 0x0807083A   # mov $3,%edx (5 bytes)
SEL_BRIDGE_VA = 0x08070D61  # mov $3,%edx (5 bytes)
IPOD_LOOP_VA = 0x0806F201   # cmpl $0x1d, -0x450(%ebp) (7 bytes)

ORIG_WAIT_SLEEP = bytes.fromhex('c7 04 24 01 00 00 00 e8 4b a7 fd ff')
ORIG_SEL_WAIT3 = bytes.fromhex('ba 03 00 00 00')
ORIG_IPOD_LOOP = bytes.fromhex('83 bd b0 fb ff ff 1d')


def _build_dyn_gain_blocks():
    # HOOK @ 0x08057b79 (5 bytes): call CAVE1_VA
    hook = b'\xe8' + struct.pack('<i', CAVE1_VA - (HOOK_VA + 5))
    assert len(hook) == 5

    # CAVE1 @ 0x08057ba2 (14 bytes):
    #   mov eax, [g_gain_q12]   (5)
    #   mov ecx, [g_cs]         (6)
    #   jmp rel8 CAVE2_VA       (2)
    #   ret                     (1) -> shared return target at CAVE1_VA + 13 = 0x08057baf
    ret_va = CAVE1_VA + 13
    rel_c2 = CAVE2_VA - (CAVE1_VA + 13)
    assert -128 <= rel_c2 <= 127
    cave1 = (
        b'\xa1' + struct.pack('<I', G_GAIN_Q12_VA)
        + b'\x8b\x0d' + struct.pack('<I', G_CS_VA)
        + bytes([0xEB, rel_c2 & 0xFF])
        + b'\xc3'
    )
    assert len(cave1) == 14

    # CAVE2 @ 0x08057c03 (13 bytes):
    #   jecxz ret_va            (2)
    #   movzx ecx, byte [ecx+24](4)
    #   jecxz ret_va            (2)
    #   jmp rel32 CAVE3_VA      (5)
    rel_ret1 = ret_va - (CAVE2_VA + 2)
    rel_ret2 = ret_va - (CAVE2_VA + 8)
    assert -128 <= rel_ret1 <= 127 and -128 <= rel_ret2 <= 127
    rel_c3 = CAVE3_VA - (CAVE2_VA + 13)
    cave2 = (
        bytes([0xE3, rel_ret1 & 0xFF])
        + bytes.fromhex('0f b6 49 18')
        + bytes([0xE3, rel_ret2 & 0xFF])
        + b'\xe9' + struct.pack('<i', rel_c3)
    )
    assert len(cave2) == 13

    # CAVE3 @ 0x08057e92 (14 bytes):
    #   not cl                  (2) -> gain = 255 - atten (0..254)
    #   imul eax, ecx           (3)
    #   sar eax, 8              (3)
    #   ret                     (1)
    #   nop * 5                 (5)
    cave3 = bytes.fromhex('f6 d1 0f af c1 c1 f8 08 c3') + (b'\x90' * 5)
    assert len(cave3) == 14

    return hook, cave1, cave2, cave3


def patch_carplay48(data: bytes, dyn_gain: bool = False, usbfast: bool = False) -> bytes:
    """Apply selected patches to pristine upstream v2026.12.14.48 nbt_carplay."""
    digest = hashlib.sha256(data).hexdigest()
    if digest != UPSTREAM48_CARPLAY_SHA256:
        raise ValueError('Unsupported nbt_carplay input sha256: %s' % digest)
    if not dyn_gain and not usbfast:
        return data

    out = bytearray(data)

    if dyn_gain:
        hook, cave1, cave2, cave3 = _build_dyn_gain_blocks()
        for va, orig, repl, name in (
            (HOOK_VA, ORIG_HOOK, hook, 'mix_main hook'),
            (CAVE1_VA, ORIG_CAVE1, cave1, 'mix_main cave1'),
            (CAVE2_VA, ORIG_CAVE2, cave2, 'mix_main cave2'),
            (CAVE3_VA, ORIG_CAVE3, cave3, 'mix_main cave3'),
        ):
            off = va - BASE
            if bytes(out[off:off + len(orig)]) != orig:
                raise ValueError('nbt_carplay %s instruction mismatch at 0x%x' % (name, va))
            out[off:off + len(repl)] = repl

    if usbfast:
        o1 = WAIT_SLEEP_VA - BASE
        if bytes(out[o1:o1 + 12]) != ORIG_WAIT_SLEEP:
            raise ValueError('nbt_carplay wait_for sleep(1) instruction mismatch')
        rel_usleep = USLEEP_PLT - (WAIT_SLEEP_VA + 12)
        out[o1:o1 + 12] = bytes.fromhex('c7 04 24') + struct.pack('<I', 200000) + b'\xe8' + struct.pack('<i', rel_usleep)

        for va, name in ((SEL_WIRED_VA, 'wired'), (SEL_BRIDGE_VA, 'bridge')):
            o = va - BASE
            if bytes(out[o:o + 5]) != ORIG_SEL_WAIT3:
                raise ValueError('nbt_carplay %s usbd_select_config wait mismatch' % name)
            out[o:o + 5] = bytes.fromhex('ba 00 00 00 00')

        o4 = IPOD_LOOP_VA - BASE
        if bytes(out[o4:o4 + 7]) != ORIG_IPOD_LOOP:
            raise ValueError('nbt_carplay end_ipod_handlers wait loop mismatch')
        out[o4:o4 + 7] = bytes.fromhex('83 bd b0 fb ff ff 02')

    result = bytes(out)
    if len(result) != len(data):
        raise ValueError('nbt_carplay output size mismatch')
    return result
