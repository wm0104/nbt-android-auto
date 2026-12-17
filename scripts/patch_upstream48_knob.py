"""Version-locked, equal-size legacy compatibility patches for upstream v2026.12.14.48 nbt_knob.

Supports two independent, composable in-place x86 patches without altering ELF size,
segments, imports, or unwind tables:
  1. wheel1 (legacy MOST 4.2 steering-wheel roller + left/right track arrows + center panel |<< >>|):
     - Swaps kl::mediaList rows to prev-first (left = previous, right = next)
     - Updates kl::mediaKey (0x0804add6) so keys 87/88 expire the cluster list and reset focus=2
       (with matching .eh_frame CFI update at 0x242d8)
     - Updates onVolKnob's PANEL_NEXT/PANEL_PREVIOUS check (0x0804c641) to call wheelAllowed()
       so NBT_WHEEL_AUX_ONLY=0 unlocks center-console |<< / >>| track buttons on B8 too
  2. vol3 (zero-process B8 30-step dynamic volume-to-zero with persistent memory):
     - Reuses dead MOST 4.2 onVolume (0x0804c790, 998B) + dead Client::logHealth (0x08061e8a, 713B)
     - Reuses dead onVolume rodata (0x08068510, 160B) + dead onVolume::ignored BSS (0x08070508)
     - Retargets route 20/00 C08 -> 15/-1/-1 (coexists cleanly with onVolKnob 15/0C and onWheel 15/02)
     - Hooks sourceNotification Client::send (0x080515d1) to also subscribe/unsubscribe 3002 15/0C
       unless NBT_VOL_OFF is set (so short-lived nbt_knob --trace helpers never interfere),
       and never resets atten=0 on exit / session change / source switch
     - Persists pos (0..30) in /var/opt/hmi/data/rw/NbtAndroidAutoRT/vol-pos across unplug/replug,
       screen sleep/wake, source switches, and head-unit reboots
     - Handles 15/0C C01 (center-console volume knob) + 15/02 401 (steering-wheel Vol+/-) via
       30-step smooth curve to exact 0 digital silence in /dev/shmem/nbt-cp-call + 24

Rejects every other input binary.
"""
import hashlib
import struct

UPSTREAM48_KNOB_SHA256 = 'e0bd97765e2e76d154889e4234f62bed63f1c6516154716154c03b10a56e83c3'

BASE = 0x08048000

# --- wheel1 anchors in v2026.12.14.48 nbt_knob ---
MEDIA_KEY = 0x0804ADD6
WHEEL_LINE = 0x0804AD6B
WHEEL_ALLOWED = 0x0804AE10
UNTIL = 0x0806F9F8
FOCUS = 0x0806F9EC
CFI_OFFSET = 0x242D9
ORIGINAL_CFI = bytes.fromhex('41 0e08 42 8502 0d05 4c 8603 8304 0000')
PATCHED_CFI = bytes.fromhex('47 0e10 8302 8603 5b 0e04 c3 c6 000000')
ORIGINAL_MEDIA_KEY = bytes.fromhex(
    '55 89e5 83ec08 891c24 89742404 89c3 89d6 85c0 741a 89d1 '
    'ba01000000 e874ffffff 89f1 ba00000000 89d8 e866ffffff '
    '8b1c24 8b742404 89ec 5d c3'
)
ROW_EDITS = (
    # Action string pointers: "next" (0x08067592) <-> "prev" (0x080675a1)
    (0x0805650D, struct.pack('<I', 0x08067592), struct.pack('<I', 0x080675A1)),
    (0x080566F9, struct.pack('<I', 0x080675A1), struct.pack('<I', 0x08067592)),
    # symbolRow(format2, symbol) fields for row 1 (next->prev) and row 3 (prev->next)
    (0x08056561, b'\x02', b'\x01'),
    (0x08056568, b'\x01', b'\x02'),
    (0x0805673E, b'\x01', b'\x02'),
    (0x08056742, b'\x02', b'\x01'),
)

# Center-console PANEL_NEXT/PANEL_PREVIOUS (15/0C C07) source check in onVolKnob:
# Replace `test %ebx,%ebx; js 804c769; cmp %ebx,%esi; jne 804c769` (16 bytes @ 0x0804c641)
# with `mov -0x5c(%ebp),%eax; call wheelAllowed; test %al,%al; je 804c788` (16 bytes).
PANEL_CHECK_VA = 0x0804C641
PANEL_EXIT_VA = 0x0804C788
ORIG_PANEL_CHECK = bytes.fromhex('85 db 0f 88 20 01 00 00 39 de 0f 85 18 01 00 00')

# --- vol3 anchors in v2026.12.14.48 nbt_knob ---
PLT_CALLOC = 0x080493F8
PLT_OPEN = 0x08049428
PLT_GETENV = 0x08049448
PLT_DLSYM = 0x08049548
PLT_FCLOSE = 0x08049618
PLT_FREAD = 0x08049638
PLT_FOPEN = 0x08049648
PLT_WRITE = 0x080496A8
PLT_CLOSE = 0x080496E8
PLT_FPRINTF = 0x08049788
PLT_STRSTR = 0x08049828
PLT_ATOI = 0x08049858
PLT_PRINTF = 0x08049888
PLT_DLOPEN = 0x080498B8
FN_CLIENT_SEND = 0x0806387E

STR_STATE_PATH = 0x080668D6
STR_STATE_RUNNING = 0x080668EC
STR_KIND_CARPLAY = 0x080668FA
STR_FMT_DN = 0x08066A0C       # "%d\n"
STR_SOURCE_PATH = 0x08066C4F
STR_MODE_W = 0x08066C85       # "w"
STR_MODE_R = 0x0806707F
STR_SESSION = 0x08067BA5      # "session="

BSS_G_VOL = 0x08070508  # onVolume::ignored (dead once onVolume replaced)

RODATA_VA = 0x08068510  # contiguous dead onVolume format strings (0x08068510..0x080685b1, 161B)
RODATA_LEN = 160

ONVOL_VA = 0x0804C790
ONVOL_LEN = 0x3E6       # 998 bytes
LOGHEALTH_VA = 0x08061E8A
LOGHEALTH_LEN = 0x2C9   # 713 bytes

ROUTE_PATCHES = (
    (0x080597D0, 'c744240c080c0000', 'c744240cffffffff'),  # fkt: 0xC08 -> -1
    (0x080597D8, 'c744240800000000', 'c7442408ffffffff'),  # inst: 0 -> -1
    (0x080597E0, 'c744240420000000', 'c744240415000000'),  # fblock: 0x20 -> 0x15
)
SRC_NOTIF_CALL_VA = 0x080515D1
ORIG_SRC_NOTIF_CALL = bytes.fromhex('e8 a8 22 01 00')

CURVE_BYTES = bytes([
    255, 254, 253, 251, 249, 246, 242, 238, 233, 227,
    220, 213, 205, 196, 187, 177, 167, 156, 145, 134,
    122, 110,  98,  86,  74,  62,  50,  38,  26,  13, 0,
])

RODATA_ITEMS = [
    ('SHM_PATH', b'/dev/shmem/nbt-cp-call\x00'),
    ('LIBC_SO',  b'libc.so.3\x00'),
    ('PHONE1',   b'phone=1\x00'),
    ('FMT_LOG',  b'[Vol] pos=%d atten=%u\n\x00'),
    ('CURVE',    CURVE_BYTES),
    ('LSEEK',    b'lseek\x00'),
    ('VOL_POS',  b'/var/opt/hmi/data/rw/NbtAndroidAutoRT/vol-pos\x00'),
    ('ENV_OFF',  b'NBT_VOL_OFF\x00'),
]


def _pack_rodata(base_va, max_len, items):
    buf = bytearray()
    addrs = {}
    for name, raw in items:
        addrs[name] = base_va + len(buf)
        buf.extend(raw)
    assert len(buf) <= max_len
    buf.extend(b'\x00' * (max_len - len(buf)))
    return bytes(buf), addrs


class _Asm32:
    def __init__(self, base_va: int):
        self.base = base_va
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    @property
    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str):
        assert name not in self.labels
        self.labels[name] = self.pc

    def emit(self, hex_str: str):
        self.buf.extend(bytes.fromhex(hex_str))

    def u32(self, v: int):
        self.buf.extend(struct.pack('<I', v & 0xFFFFFFFF))

    def call_va(self, va):
        self.buf.append(0xE8)
        self.fixups.append((len(self.buf), 4, va))
        self.buf.extend(b'\x00\x00\x00\x00')

    def call(self, lbl: str):
        self.call_va(lbl)

    def jmp(self, lbl: str):
        self.buf.append(0xE9)
        self.fixups.append((len(self.buf), 4, lbl))
        self.buf.extend(b'\x00\x00\x00\x00')

    def jmp8(self, lbl: str):
        self.buf.append(0xEB)
        self.fixups.append((len(self.buf), 1, lbl))
        self.buf.append(0x00)

    def jcc8(self, opcode: int, lbl: str):
        self.buf.append(opcode)
        self.fixups.append((len(self.buf), 1, lbl))
        self.buf.append(0x00)

    def jcc32(self, op2: int, lbl: str):
        self.buf.extend(bytes([0x0F, op2]))
        self.fixups.append((len(self.buf), 4, lbl))
        self.buf.extend(b'\x00\x00\x00\x00')

    def finish(self, ext_labels=None) -> bytes:
        syms = dict(self.labels)
        if ext_labels:
            syms.update(ext_labels)
        for off, sz, tgt in self.fixups:
            t_va = syms[tgt] if isinstance(tgt, str) else tgt
            rel = t_va - (self.base + off + sz)
            if sz == 1:
                assert -128 <= rel <= 127, f'rel8 out of range ({rel}) to {tgt}'
                self.buf[off] = rel & 0xFF
            else:
                self.buf[off:off + 4] = struct.pack('<i', rel)
        return bytes(self.buf)


def _media_key_code():
    code = bytearray.fromhex('85 c0 74 00 53 56 50 89 d3 89 d1 31 d2 42')
    def call(address):
        code.extend(b'\xe8' + struct.pack('<i', address - (MEDIA_KEY + len(code) + 5)))
    call(WHEEL_LINE)
    code.extend(bytes.fromhex('8b 04 24 89 d9 31 d2'))
    call(WHEEL_LINE)
    code.extend(bytes.fromhex('58 5e 5b 83 e8 57 83 f8 01 77 0f d9 e8 df 3d'))
    code.extend(struct.pack('<I', UNTIL))
    code.extend(b'\xc6\x05' + struct.pack('<I', FOCUS) + b'\x02\xc3')
    code[3] = len(code) - 5
    assert len(code) <= len(ORIGINAL_MEDIA_KEY)
    return bytes(code).ljust(len(ORIGINAL_MEDIA_KEY), b'\x90')


def _panel_check_code():
    code = bytearray()
    code.extend(bytes.fromhex('8b 45 a4'))  # mov -0x5c(%ebp), %eax (label)
    code.extend(b'\xe8' + struct.pack('<i', WHEEL_ALLOWED - (PANEL_CHECK_VA + len(code) + 5)))
    code.extend(bytes.fromhex('84 c0'))     # test %al, %al
    code.extend(b'\x0f\x84' + struct.pack('<i', PANEL_EXIT_VA - (PANEL_CHECK_VA + len(code) + 6)))
    assert len(code) == len(ORIG_PANEL_CHECK)
    return bytes(code)


def _build_vol3_code():
    ro, A = _pack_rodata(RODATA_VA, RODATA_LEN, RODATA_ITEMS)

    a1 = _Asm32(ONVOL_VA)
    a1.label('onVolume_new')
    a1.emit('55 89 e5 81 ec d8 00 00 00')
    a1.emit('89 5d f4 89 75 f8 89 7d fc')
    a1.emit('8b 5d 08')

    a1.emit('0f b6 43 11')
    a1.emit('0f b7 53 12')
    a1.emit('3c 0c'); a1.jcc8(0x75, 'chk_wheel')
    a1.emit('66 81 fa 01 0c'); a1.jcc32(0x85, 'ret_epilogue')

    # Center-console volume knob (15/0C fkt=C01): validate dir BEFORE allocating state
    a1.emit('83 7b 20 02'); a1.jcc32(0x82, 'ret_epilogue')
    a1.emit('8b 43 1c')
    a1.emit('0f b6 08')
    a1.emit('0f b6 50 01')
    a1.emit('49')
    a1.emit('83 f9 01'); a1.jcc32(0x87, 'ret_epilogue')
    a1.emit('8d 44 09 ff')
    a1.emit('83 fa 02'); a1.jcc8(0x72, 'cnt_one')
    a1.emit('83 fa 04'); a1.jcc8(0x76, 'cnt_ok')
    a1.label('cnt_one')
    a1.emit('6a 01 5a')
    a1.label('cnt_ok')
    a1.emit('0f af c2')
    a1.emit('89 85 48 ff ff ff')
    a1.call('vol_ensure_state')
    a1.emit('85 f6'); a1.jcc32(0x84, 'ret_epilogue')
    a1.emit('8d bd 50 ff ff ff')
    a1.call('vol_check_session')
    a1.emit('84 c0'); a1.jcc32(0x84, 'ret_epilogue')
    a1.emit('8b 85 48 ff ff ff')
    a1.jmp('apply_step')

    # Steering-wheel Vol+/- (15/02 fkt=401)
    a1.label('chk_wheel')
    a1.emit('3c 02'); a1.jcc32(0x85, 'ret_epilogue')
    a1.emit('66 81 fa 01 04'); a1.jcc32(0x85, 'ret_epilogue')
    a1.emit('83 7b 20 04'); a1.jcc32(0x82, 'ret_epilogue')
    a1.emit('8b 43 1c')
    a1.emit('66 83 38 00'); a1.jcc32(0x85, 'ret_epilogue')
    a1.emit('80 78 03 01'); a1.jcc32(0x85, 'ret_epilogue')
    a1.emit('0f b6 48 02')
    a1.emit('84 c9'); a1.jcc8(0x75, 'w_pressed')
    a1.emit('8b 35'); a1.u32(BSS_G_VOL)
    a1.emit('85 f6'); a1.jcc32(0x84, 'ret_epilogue')
    a1.emit('c6 46 12 00')
    a1.jmp('ret_epilogue')

    a1.label('w_pressed')
    a1.emit('49')
    a1.emit('83 f9 01'); a1.jcc32(0x87, 'ret_epilogue')
    a1.emit('8d 44 09 ff')
    a1.emit('89 85 48 ff ff ff')
    a1.call('vol_ensure_state')
    a1.emit('85 f6'); a1.jcc32(0x84, 'ret_epilogue')
    a1.emit('8d bd 50 ff ff ff')
    a1.call('vol_check_session')
    a1.emit('84 c0'); a1.jcc32(0x84, 'ret_epilogue')
    a1.emit('8b 85 48 ff ff ff')
    a1.emit('8b 53 24')
    a1.emit('0f be 4e 12')
    a1.emit('39 c8'); a1.jcc8(0x74, 'w_held')
    a1.emit('88 46 12')
    a1.emit('89 56 08')
    a1.emit('89 56 0c')
    a1.jmp8('apply_step')

    a1.label('w_held')
    a1.emit('89 d1 2b 4e 08')
    a1.emit('81 f9 c2 01 00 00'); a1.jcc8(0x72, 'ret_epilogue')
    a1.emit('89 d1 2b 4e 0c')
    a1.emit('83 f9 55'); a1.jcc8(0x72, 'ret_epilogue')
    a1.emit('89 56 0c')

    a1.label('apply_step')
    a1.emit('0f be 4e 10')
    a1.emit('01 c8')
    a1.emit('85 c0'); a1.jcc8(0x79, 'clamp_hi')
    a1.emit('31 c0')
    a1.label('clamp_hi')
    a1.emit('83 f8 1e'); a1.jcc8(0x7e, 'clamp_ok')
    a1.emit('6a 1e 58')
    a1.label('clamp_ok')
    a1.emit('39 c8'); a1.jcc8(0x75, 'do_step')
    a1.emit('80 7e 14 00'); a1.jcc8(0x75, 'ret_epilogue')
    a1.label('do_step')
    a1.emit('88 46 10')
    a1.emit('89 c3')
    a1.emit('0f b6 80'); a1.u32(A['CURVE'])
    a1.emit('89 85 48 ff ff ff')
    a1.call('vol_write_atten')
    a1.emit('84 c0'); a1.jcc8(0x74, 'ret_epilogue')
    a1.emit('89 d8')
    a1.call('vol_save_pos')
    a1.emit('8b 85 48 ff ff ff')
    a1.emit('89 44 24 08')
    a1.emit('89 5c 24 04')
    a1.emit('c7 04 24'); a1.u32(A['FMT_LOG'])
    a1.call_va(PLT_PRINTF)

    a1.label('ret_epilogue')
    a1.emit('8b 5d f4 8b 75 f8 8b 7d fc 89 ec 5d c3')

    # Helper: allocate BSS_G_VOL once, check NBT_VOL_OFF, load saved vol-pos (0..30, default 30)
    a1.label('vol_ensure_state')
    a1.emit('8b 35'); a1.u32(BSS_G_VOL)
    a1.emit('85 f6'); a1.jcc8(0x74, 'ves_alloc')
    a1.label('ves_chk_passive')
    a1.emit('80 7e 15 00'); a1.jcc8(0x74, 'ves_ret')
    a1.emit('31 f6')
    a1.label('ves_ret')
    a1.emit('c3')

    a1.label('ves_alloc')
    a1.emit('57 83 ec 28')
    a1.emit('c7 44 24 04 20 00 00 00')
    a1.emit('c7 04 24 01 00 00 00')
    a1.call_va(PLT_CALLOC)
    a1.emit('85 c0'); a1.jcc8(0x74, 'ves_fail')
    a1.emit('89 c6')
    a1.emit('c6 46 10 1e')
    a1.emit('c7 04 24'); a1.u32(A['ENV_OFF'])
    a1.call_va(PLT_GETENV)
    a1.emit('85 c0'); a1.jcc8(0x74, 'ves_load_pos')
    a1.emit('c6 46 15 01')
    a1.jmp8('ves_store')

    a1.label('ves_load_pos')
    a1.emit('8d 7c 24 10')
    a1.emit('b8'); a1.u32(A['VOL_POS'])
    a1.emit('6a 0f 5a')
    a1.call('read_small_file')
    a1.emit('85 c0'); a1.jcc8(0x7e, 'ves_store')
    a1.emit('0f b6 07')
    a1.emit('83 e8 30')
    a1.emit('83 f8 09'); a1.jcc8(0x77, 'ves_store')
    a1.emit('89 3c 24')
    a1.call_va(PLT_ATOI)
    a1.emit('85 c0'); a1.jcc8(0x79, 'ves_clamp_hi')
    a1.emit('31 c0')
    a1.label('ves_clamp_hi')
    a1.emit('83 f8 1e'); a1.jcc8(0x7e, 'ves_set_pos')
    a1.emit('6a 1e 58')
    a1.label('ves_set_pos')
    a1.emit('88 46 10')

    a1.label('ves_store')
    a1.emit('89 35'); a1.u32(BSS_G_VOL)
    a1.emit('83 c4 28 5f')
    a1.jmp('ves_chk_passive')

    a1.label('ves_fail')
    a1.emit('31 f6 83 c4 28 5f c3')

    # Helper: persist pos (%eax) to /var/opt/hmi/data/rw/NbtAndroidAutoRT/vol-pos
    a1.label('vol_save_pos')
    a1.emit('53 56 83 ec 14')
    a1.emit('89 c6')
    a1.emit('c7 44 24 04'); a1.u32(STR_MODE_W)
    a1.emit('c7 04 24'); a1.u32(A['VOL_POS'])
    a1.call_va(PLT_FOPEN)
    a1.emit('85 c0'); a1.jcc8(0x74, 'vsp_ret')
    a1.emit('89 c3')
    a1.emit('89 74 24 08')
    a1.emit('c7 44 24 04'); a1.u32(STR_FMT_DN)
    a1.emit('89 1c 24')
    a1.call_va(PLT_FPRINTF)
    a1.emit('89 1c 24')
    a1.call_va(PLT_FCLOSE)
    a1.label('vsp_ret')
    a1.emit('83 c4 14 5e 5b c3')

    a2 = _Asm32(LOGHEALTH_VA)

    a2.label('read_small_file')
    a2.emit('53 83 ec 18')
    a2.emit('89 54 24 14')
    a2.emit('c7 44 24 04'); a2.u32(STR_MODE_R)
    a2.emit('89 04 24')
    a2.call_va(PLT_FOPEN)
    a2.emit('85 c0'); a2.jcc8(0x74, 'rsf_ret')
    a2.emit('89 c3')
    a2.emit('8b 54 24 14')
    a2.emit('89 5c 24 0c')
    a2.emit('89 54 24 08')
    a2.emit('c7 44 24 04 01 00 00 00')
    a2.emit('89 3c 24')
    a2.call_va(PLT_FREAD)
    a2.emit('c6 04 07 00')
    a2.emit('89 44 24 14')
    a2.emit('89 1c 24')
    a2.call_va(PLT_FCLOSE)
    a2.emit('8b 44 24 14')
    a2.label('rsf_ret')
    a2.emit('83 c4 18 5b c3')

    a2.label('vol_check_session')
    a2.emit('53 83 ec 18')
    a2.emit('b8'); a2.u32(STR_SOURCE_PATH)
    a2.emit('6a 0f 5a')
    a2.call('read_small_file')
    a2.emit('83 f8 04'); a2.jcc32(0x82, 'vcs_inactive')
    a2.emit('81 3f 30 30 62 38'); a2.jcc32(0x85, 'vcs_inactive')

    a2.emit('b8'); a2.u32(STR_STATE_PATH)
    a2.emit('ba 9f 00 00 00')
    a2.call('read_small_file')
    a2.emit('85 c0'); a2.jcc32(0x84, 'vcs_inactive')

    for needle in (STR_STATE_RUNNING, A['PHONE1'], STR_KIND_CARPLAY):
        a2.emit('c7 44 24 04'); a2.u32(needle)
        a2.emit('89 3c 24')
        a2.call_va(PLT_STRSTR)
        a2.emit('85 c0'); a2.jcc32(0x84, 'vcs_inactive')

    a2.emit('c7 44 24 04'); a2.u32(STR_SESSION)
    a2.emit('89 3c 24')
    a2.call_va(PLT_STRSTR)
    a2.emit('85 c0'); a2.jcc8(0x74, 'vcs_sn_ok')
    a2.emit('83 c0 08 89 04 24')
    a2.call_va(PLT_ATOI)
    a2.label('vcs_sn_ok')
    a2.emit('89 c3')
    a2.emit('0f b6 56 11')
    a2.emit('84 d2'); a2.jcc8(0x74, 'vcs_arm')
    a2.emit('39 5e 04'); a2.jcc8(0x74, 'vcs_ret1')
    a2.label('vcs_arm')
    a2.emit('c6 46 11 01')
    a2.emit('89 5e 04')
    a2.emit('c6 46 12 00')
    a2.emit('c6 46 14 00')
    a2.label('vcs_ret1')
    a2.emit('b0 01 83 c4 18 5b c3')

    a2.label('vcs_inactive')
    a2.emit('c6 46 11 00')
    a2.emit('c6 46 12 00')
    a2.emit('31 c0 83 c4 18 5b c3')

    a2.label('vol_write_atten')
    a2.emit('53 83 ec 18')
    a2.emit('88 44 24 10')
    a2.emit('80 7e 14 00'); a2.jcc8(0x74, 'vwa_go')
    a2.emit('38 46 13'); a2.jcc8(0x75, 'vwa_go')
    a2.emit('b0 01 83 c4 18 5b c3')

    a2.label('vwa_go')
    a2.emit('8b 06 85 c0'); a2.jcc8(0x75, 'vwa_have_lseek')
    a2.emit('c7 44 24 04 02 01 00 00')
    a2.emit('c7 04 24'); a2.u32(A['LIBC_SO'])
    a2.call_va(PLT_DLOPEN)
    a2.emit('85 c0'); a2.jcc32(0x84, 'vwa_fail')
    a2.emit('c7 44 24 04'); a2.u32(A['LSEEK'])
    a2.emit('89 04 24')
    a2.call_va(PLT_DLSYM)
    a2.emit('85 c0'); a2.jcc32(0x84, 'vwa_fail')
    a2.emit('89 06')

    a2.label('vwa_have_lseek')
    a2.emit('c7 44 24 04 02 00 00 00')
    a2.emit('c7 04 24'); a2.u32(A['SHM_PATH'])
    a2.call_va(PLT_OPEN)
    a2.emit('85 c0'); a2.jcc8(0x78, 'vwa_fail')
    a2.emit('89 c3')

    a2.emit('c7 44 24 08 02 00 00 00')
    a2.emit('c7 44 24 04 00 00 00 00')
    a2.emit('89 1c 24')
    a2.emit('ff 16')
    a2.emit('3d 40 80 00 00'); a2.jcc8(0x7c, 'vwa_close_fail')

    a2.emit('c7 44 24 08 00 00 00 00')
    a2.emit('c7 44 24 04 18 00 00 00')
    a2.emit('89 1c 24')
    a2.emit('ff 16')
    a2.emit('83 f8 18'); a2.jcc8(0x75, 'vwa_close_fail')

    a2.emit('c7 44 24 08 01 00 00 00')
    a2.emit('8d 44 24 10 89 44 24 04 89 1c 24')
    a2.call_va(PLT_WRITE)
    a2.emit('83 f8 01'); a2.jcc8(0x75, 'vwa_close_fail')

    a2.emit('89 1c 24')
    a2.call_va(PLT_CLOSE)
    a2.emit('0f b6 44 24 10 88 46 13 c6 46 14 01')
    a2.emit('b0 01 83 c4 18 5b c3')

    a2.label('vwa_close_fail')
    a2.emit('89 1c 24')
    a2.call_va(PLT_CLOSE)
    a2.label('vwa_fail')
    a2.emit('31 c0 83 c4 18 5b c3')

    a2.label('send_both_notif')
    a2.emit('53 56 83 ec 14')
    a2.emit('8b 5c 24 20 8b 74 24 24')
    a2.emit('89 74 24 04 89 1c 24')
    a2.call_va(FN_CLIENT_SEND)
    a2.emit('89 44 24 0c')
    a2.emit('c7 04 24'); a2.u32(A['ENV_OFF'])
    a2.call_va(PLT_GETENV)
    a2.emit('85 c0'); a2.jcc8(0x75, 'sbn_done')
    a2.emit('66 c7 46 0c 02 30')
    a2.emit('c6 46 10 15')
    a2.emit('c6 46 11 0c')
    a2.emit('8b 46 20 85 c0'); a2.jcc8(0x74, 'sbn_send2')
    a2.emit('c6 40 04 01')
    a2.label('sbn_send2')
    a2.emit('89 74 24 04 89 1c 24')
    a2.call_va(FN_CLIENT_SEND)
    a2.label('sbn_done')
    a2.emit('8b 44 24 0c')
    a2.emit('83 c4 14 5e 5b c3')

    code1 = a1.finish(ext_labels=a2.labels)
    code2 = a2.finish(ext_labels=a1.labels)
    all_labels = {**a1.labels, **a2.labels}
    assert len(code1) <= ONVOL_LEN and len(code2) <= LOGHEALTH_LEN
    return code1.ljust(ONVOL_LEN, b'\x90'), code2.ljust(LOGHEALTH_LEN, b'\x90'), ro, all_labels['send_both_notif'], all_labels


def patch_knob48(data: bytes, wheel1: bool = False, vol3: bool = False) -> bytes:
    """Apply selected patches to pristine upstream v2026.12.14.48 nbt_knob."""
    digest = hashlib.sha256(data).hexdigest()
    if digest != UPSTREAM48_KNOB_SHA256:
        raise ValueError('Unsupported nbt_knob input sha256: %s' % digest)
    if not wheel1 and not vol3:
        return data

    out = bytearray(data)

    if wheel1:
        edits = ROW_EDITS + (
            (MEDIA_KEY, ORIGINAL_MEDIA_KEY, _media_key_code()),
            (PANEL_CHECK_VA, ORIG_PANEL_CHECK, _panel_check_code()),
        )
        for address, before, after in edits:
            offset = address - BASE
            if bytes(out[offset:offset + len(before)]) != before or len(before) != len(after):
                raise ValueError('Legacy wheel1 instruction mismatch at 0x%x' % address)
            out[offset:offset + len(after)] = after
        if bytes(out[CFI_OFFSET:CFI_OFFSET + len(ORIGINAL_CFI)]) != ORIGINAL_CFI:
            raise ValueError('Legacy wheel1 unwind table mismatch')
        out[CFI_OFFSET:CFI_OFFSET + len(ORIGINAL_CFI)] = PATCHED_CFI

    if vol3:
        code1, code2, ro, send_both_va, _ = _build_vol3_code()

        off_onvol = ONVOL_VA - BASE
        if bytes(out[off_onvol:off_onvol + 18]) != bytes.fromhex('5589e581ecd8000000895df48975f8897dfc'):
            raise ValueError('vol3 onVolume prologue mismatch')
        out[off_onvol:off_onvol + ONVOL_LEN] = code1

        off_lh = LOGHEALTH_VA - BASE
        if bytes(out[off_lh:off_lh + 16]) != bytes.fromhex('5589e581ece8000000895df48975f889'):
            raise ValueError('vol3 logHealth prologue mismatch')
        out[off_lh:off_lh + LOGHEALTH_LEN] = code2

        off_ro = RODATA_VA - BASE
        if not bytes(out[off_ro:off_ro + 20]).startswith(b'[Volume] %u of %u ('):
            raise ValueError('vol3 rodata anchor mismatch')
        out[off_ro:off_ro + RODATA_LEN] = ro

        for va, old_hex, new_hex in ROUTE_PATCHES:
            off = va - BASE
            ob, nb = bytes.fromhex(old_hex), bytes.fromhex(new_hex)
            if bytes(out[off:off + len(ob)]) != ob:
                raise ValueError('vol3 route patch mismatch at 0x%x' % va)
            out[off:off + len(nb)] = nb

        off_call = SRC_NOTIF_CALL_VA - BASE
        if bytes(out[off_call:off_call + 5]) != ORIG_SRC_NOTIF_CALL:
            raise ValueError('vol3 sourceNotification call mismatch')
        out[off_call:off_call + 5] = b'\xe8' + struct.pack('<i', send_both_va - (SRC_NOTIF_CALL_VA + 5))

    result = bytes(out)
    if len(result) != len(data):
        raise ValueError('nbt_knob output size mismatch')
    return result
