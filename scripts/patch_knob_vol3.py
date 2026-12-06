"""Zero-process, zero-second-MOST-client CarPlay dynamic volume patch inside nbt_knob (vol3).

Stacks cleanly on top of the car-verified wheel1 patch (v2026.12.04.13-fbab094a nbt_knob):
  - ZERO extra processes (eliminates nbt_vol_watch and vol-owner.sh completely).
  - ZERO second MOST client on DSYSMOSTServer.
  - Uses ONLY two 100%-dead functions:
      1) onVolume @ 0x0804B475 (572 bytes, dead MOST 4.2 route 20/00 C08)
      2) nbt::most::Client::logHealth() @ 0x0805F7AE (713 bytes, 0 callers/refs)
    onTap @ 0x0804A8C1 and notifyAll @ 0x0804EDF4 remain 100% intact.
  - Handles 15/0C fkt=C01 (center-console knob) and 15/02 fkt=401 (steering-wheel Vol+/-)
    using the car-verified 30-step gentle curve to exact 0 silence via /dev/shmem/nbt-cp-call+24.
"""
import hashlib
import struct
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from patch_legacy_wheel import UPSTREAM_SHA256, PATCHED_SHA256, patch_knob

BASE = 0x08048000
VOL3_SHA256 = '1409cdc66adf58cc65b1224df856f5035eaabaeeecae4299da2151f6c3e57e0a'

PLT_OPEN = 0x080493AC
PLT_CALLOC = 0x0804937C
PLT_DLSYM = 0x080494AC
PLT_FCLOSE = 0x0804957C
PLT_FREAD = 0x0804959C
PLT_FOPEN = 0x080495AC
PLT_WRITE = 0x080495FC
PLT_CLOSE = 0x0804963C
PLT_STRSTR = 0x0804976C
PLT_ATOI = 0x0804978C
PLT_PRINTF = 0x080497BC
PLT_DLOPEN = 0x080497EC
FN_CLIENT_SEND = 0x080611A2

STR_STATE_PATH = 0x08064335
STR_STATE_RUNNING = 0x0806434B
STR_KIND_CARPLAY = 0x08064359
STR_SOURCE_PATH = 0x0806463E
STR_MODE_R = 0x080648FF

BSS_G_VOL = 0x0806D230

RODATA1_VA = 0x0806446D
RODATA1_LEN = 85
RODATA2_VA = 0x080659D4
RODATA2_LEN = 37

ONVOL_VA = 0x0804B475
ONVOL_LEN = 572
LOGHEALTH_VA = 0x0805F7AE
LOGHEALTH_LEN = 713

CURVE_BYTES = bytes([
    255, 254, 253, 251, 249, 246, 242, 238, 233, 227,
    220, 213, 205, 196, 187, 177, 167, 156, 145, 134,
    122, 110,  98,  86,  74,  62,  50,  38,  26,  13, 0,
])

RODATA1_ITEMS = [
    ('SHM_PATH', b'/dev/shmem/nbt-cp-call\x00'),
    ('LIBC_SO',  b'libc.so.3\x00'),
    ('PHONE1',   b'phone=1\x00'),
    ('SESSION',  b'session=\x00'),
    ('FMT_LOG',  b'[Vol] pos=%d atten=%u\n\x00'),
]
RODATA2_ITEMS = [
    ('CURVE',    CURVE_BYTES),
    ('LSEEK',    b'lseek\x00'),
]


def pack_rodata(base_va, max_len, items):
    buf = bytearray()
    addrs = {}
    for name, raw in items:
        addrs[name] = base_va + len(buf)
        buf.extend(raw)
    assert len(buf) <= max_len
    buf.extend(b'\x00' * (max_len - len(buf)))
    return bytes(buf), addrs


class Asm32:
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


def build_code():
    ro1, a1 = pack_rodata(RODATA1_VA, RODATA1_LEN, RODATA1_ITEMS)
    ro2, a2 = pack_rodata(RODATA2_VA, RODATA2_LEN, RODATA2_ITEMS)
    A = {**a1, **a2}

    a1_asm = Asm32(ONVOL_VA)
    a1_asm.label('onVolume_new')
    a1_asm.emit('55 89 e5 81 ec d8 00 00 00')
    a1_asm.emit('89 5d f4 89 75 f8 89 7d fc')
    a1_asm.emit('8b 5d 08')

    a1_asm.emit('0f b6 43 11')
    a1_asm.emit('0f b7 53 12')
    a1_asm.emit('3c 0c'); a1_asm.jcc8(0x75, 'chk_wheel')
    a1_asm.emit('66 81 fa 01 0c'); a1_asm.jcc8(0x74, 'matched')
    a1_asm.jmp('ret_epilogue')

    a1_asm.label('chk_wheel')
    a1_asm.emit('3c 02'); a1_asm.jcc32(0x85, 'ret_epilogue')
    a1_asm.emit('66 81 fa 01 04'); a1_asm.jcc32(0x85, 'ret_epilogue')

    a1_asm.label('matched')
    a1_asm.emit('8b 35'); a1_asm.u32(BSS_G_VOL)
    a1_asm.emit('85 f6'); a1_asm.jcc8(0x75, 'have_st')
    a1_asm.emit('c7 44 24 04 20 00 00 00')
    a1_asm.emit('c7 04 24 01 00 00 00')
    a1_asm.call_va(PLT_CALLOC)
    a1_asm.emit('85 c0'); a1_asm.jcc32(0x84, 'ret_epilogue')
    a1_asm.emit('89 c6')
    a1_asm.emit('c6 46 10 1e')
    a1_asm.emit('89 35'); a1_asm.u32(BSS_G_VOL)

    a1_asm.label('have_st')
    a1_asm.emit('8d bd 50 ff ff ff')
    a1_asm.emit('66 81 7b 12 01 0c')
    a1_asm.jcc8(0x75, 'handle_401')

    a1_asm.emit('83 7b 20 02'); a1_asm.jcc32(0x82, 'ret_epilogue')
    a1_asm.emit('8b 43 1c')
    a1_asm.emit('0f b6 08')
    a1_asm.emit('0f b6 50 01')
    a1_asm.emit('49')
    a1_asm.emit('83 f9 01'); a1_asm.jcc32(0x87, 'ret_epilogue')
    a1_asm.emit('8d 44 09 ff')
    a1_asm.emit('83 fa 02'); a1_asm.jcc8(0x72, 'cnt_one')
    a1_asm.emit('83 fa 04'); a1_asm.jcc8(0x76, 'cnt_ok')
    a1_asm.label('cnt_one')
    a1_asm.emit('6a 01 5a')
    a1_asm.label('cnt_ok')
    a1_asm.emit('0f af c2')
    a1_asm.emit('89 c3')
    a1_asm.call('vol_check_session')
    a1_asm.emit('84 c0'); a1_asm.jcc32(0x84, 'ret_epilogue')
    a1_asm.emit('89 d8')
    a1_asm.jmp('apply_step')

    a1_asm.label('handle_401')
    a1_asm.emit('83 7b 20 04'); a1_asm.jcc32(0x82, 'ret_epilogue')
    a1_asm.emit('8b 43 1c')
    a1_asm.emit('66 83 38 00'); a1_asm.jcc32(0x85, 'ret_epilogue')
    a1_asm.emit('80 78 03 01'); a1_asm.jcc32(0x85, 'ret_epilogue')
    a1_asm.emit('0f b6 48 02')
    a1_asm.emit('84 c9'); a1_asm.jcc8(0x75, 'w_pressed')
    a1_asm.emit('c6 46 12 00')
    a1_asm.emit('80 7e 11 00'); a1_asm.jcc32(0x84, 'ret_epilogue')
    a1_asm.call('vol_check_session')
    a1_asm.jmp('ret_epilogue')

    a1_asm.label('w_pressed')
    a1_asm.emit('49')
    a1_asm.emit('83 f9 01'); a1_asm.jcc32(0x87, 'ret_epilogue')
    a1_asm.emit('8d 44 09 ff')
    a1_asm.emit('89 85 48 ff ff ff')
    a1_asm.call('vol_check_session')
    a1_asm.emit('84 c0'); a1_asm.jcc32(0x84, 'ret_epilogue')
    a1_asm.emit('8b 85 48 ff ff ff')
    a1_asm.emit('8b 53 24')
    a1_asm.emit('0f be 4e 12')
    a1_asm.emit('39 c8'); a1_asm.jcc8(0x74, 'w_held')
    a1_asm.emit('88 46 12')
    a1_asm.emit('89 56 08')
    a1_asm.emit('89 56 0c')
    a1_asm.jmp8('apply_step')

    a1_asm.label('w_held')
    a1_asm.emit('89 d1 2b 4e 08')
    a1_asm.emit('81 f9 c2 01 00 00'); a1_asm.jcc8(0x72, 'ret_epilogue')
    a1_asm.emit('89 d1 2b 4e 0c')
    a1_asm.emit('83 f9 55'); a1_asm.jcc8(0x72, 'ret_epilogue')
    a1_asm.emit('89 56 0c')

    a1_asm.label('apply_step')
    a1_asm.emit('0f be 4e 10')
    a1_asm.emit('01 c8')
    a1_asm.emit('85 c0'); a1_asm.jcc8(0x79, 'clamp_hi')
    a1_asm.emit('31 c0')
    a1_asm.label('clamp_hi')
    a1_asm.emit('83 f8 1e'); a1_asm.jcc8(0x7e, 'clamp_ok')
    a1_asm.emit('6a 1e 58')
    a1_asm.label('clamp_ok')
    a1_asm.emit('39 c8'); a1_asm.jcc8(0x75, 'do_step')
    a1_asm.emit('80 7e 14 00'); a1_asm.jcc8(0x75, 'ret_epilogue')
    a1_asm.label('do_step')
    a1_asm.emit('88 46 10')
    a1_asm.emit('89 c3')
    a1_asm.emit('0f b6 80'); a1_asm.u32(A['CURVE'])
    a1_asm.emit('89 85 48 ff ff ff')
    a1_asm.call('vol_write_atten')
    a1_asm.emit('84 c0'); a1_asm.jcc8(0x74, 'ret_epilogue')
    a1_asm.emit('8b 85 48 ff ff ff')
    a1_asm.emit('89 44 24 08')
    a1_asm.emit('89 5c 24 04')
    a1_asm.emit('c7 04 24'); a1_asm.u32(A['FMT_LOG'])
    a1_asm.call_va(PLT_PRINTF)

    a1_asm.label('ret_epilogue')
    a1_asm.emit('8b 5d f4 8b 75 f8 8b 7d fc 89 ec 5d c3')

    a2_asm = Asm32(LOGHEALTH_VA)

    a2_asm.label('read_small_file')
    a2_asm.emit('53 83 ec 18')
    a2_asm.emit('89 54 24 14')
    a2_asm.emit('c7 44 24 04'); a2_asm.u32(STR_MODE_R)
    a2_asm.emit('89 04 24')
    a2_asm.call_va(PLT_FOPEN)
    a2_asm.emit('85 c0'); a2_asm.jcc8(0x74, 'rsf_ret')
    a2_asm.emit('89 c3')
    a2_asm.emit('8b 54 24 14')
    a2_asm.emit('89 5c 24 0c')
    a2_asm.emit('89 54 24 08')
    a2_asm.emit('c7 44 24 04 01 00 00 00')
    a2_asm.emit('89 3c 24')
    a2_asm.call_va(PLT_FREAD)
    a2_asm.emit('c6 04 07 00')
    a2_asm.emit('89 44 24 14')
    a2_asm.emit('89 1c 24')
    a2_asm.call_va(PLT_FCLOSE)
    a2_asm.emit('8b 44 24 14')
    a2_asm.label('rsf_ret')
    a2_asm.emit('83 c4 18 5b c3')

    a2_asm.label('vol_check_session')
    a2_asm.emit('53 83 ec 18')
    a2_asm.emit('b8'); a2_asm.u32(STR_SOURCE_PATH)
    a2_asm.emit('6a 0f 5a')
    a2_asm.call('read_small_file')
    a2_asm.emit('83 f8 04'); a2_asm.jcc32(0x82, 'vcs_inactive')
    a2_asm.emit('81 3f 30 30 62 38'); a2_asm.jcc32(0x85, 'vcs_inactive')

    a2_asm.emit('b8'); a2_asm.u32(STR_STATE_PATH)
    a2_asm.emit('ba 9f 00 00 00')
    a2_asm.call('read_small_file')
    a2_asm.emit('85 c0'); a2_asm.jcc32(0x84, 'vcs_inactive')

    for needle in (STR_STATE_RUNNING, A['PHONE1'], STR_KIND_CARPLAY):
        a2_asm.emit('c7 44 24 04'); a2_asm.u32(needle)
        a2_asm.emit('89 3c 24')
        a2_asm.call_va(PLT_STRSTR)
        a2_asm.emit('85 c0'); a2_asm.jcc32(0x84, 'vcs_inactive')

    a2_asm.emit('c7 44 24 04'); a2_asm.u32(A['SESSION'])
    a2_asm.emit('89 3c 24')
    a2_asm.call_va(PLT_STRSTR)
    a2_asm.emit('85 c0'); a2_asm.jcc8(0x74, 'vcs_sn_ok')
    a2_asm.emit('83 c0 08 89 04 24')
    a2_asm.call_va(PLT_ATOI)
    a2_asm.label('vcs_sn_ok')
    a2_asm.emit('89 c3')
    a2_asm.emit('0f b6 56 11')
    a2_asm.emit('84 d2'); a2_asm.jcc8(0x74, 'vcs_arm')
    a2_asm.emit('39 5e 04'); a2_asm.jcc8(0x74, 'vcs_ret1')
    a2_asm.label('vcs_arm')
    a2_asm.emit('c6 46 11 01')
    a2_asm.emit('89 5e 04')
    a2_asm.emit('c6 46 10 1e')
    a2_asm.emit('c6 46 12 00')
    a2_asm.emit('84 d2'); a2_asm.jcc8(0x75, 'vcs_rst0')
    a2_asm.emit('80 7e 14 00'); a2_asm.jcc8(0x74, 'vcs_ret1')
    a2_asm.emit('80 7e 13 00'); a2_asm.jcc8(0x74, 'vcs_ret1')
    a2_asm.label('vcs_rst0')
    a2_asm.emit('c6 46 14 00')
    a2_asm.emit('31 c0')
    a2_asm.call('vol_write_atten')
    a2_asm.label('vcs_ret1')
    a2_asm.emit('b0 01 83 c4 18 5b c3')

    a2_asm.label('vcs_inactive')
    a2_asm.emit('80 7e 11 00'); a2_asm.jcc8(0x74, 'vcs_ret0')
    a2_asm.emit('c6 46 11 00')
    a2_asm.emit('c7 46 04 00 00 00 00')
    a2_asm.emit('c6 46 10 1e')
    a2_asm.emit('c6 46 12 00')
    a2_asm.emit('80 7e 14 00'); a2_asm.jcc8(0x74, 'vcs_ret0')
    a2_asm.emit('80 7e 13 00'); a2_asm.jcc8(0x74, 'vcs_ret0')
    a2_asm.emit('31 c0')
    a2_asm.call('vol_write_atten')
    a2_asm.label('vcs_ret0')
    a2_asm.emit('31 c0 83 c4 18 5b c3')

    a2_asm.label('vol_write_atten')
    a2_asm.emit('53 83 ec 18')
    a2_asm.emit('88 44 24 10')
    a2_asm.emit('80 7e 14 00'); a2_asm.jcc8(0x74, 'vwa_go')
    a2_asm.emit('38 46 13'); a2_asm.jcc8(0x75, 'vwa_go')
    a2_asm.emit('b0 01 83 c4 18 5b c3')

    a2_asm.label('vwa_go')
    a2_asm.emit('8b 06 85 c0'); a2_asm.jcc8(0x75, 'vwa_have_lseek')
    a2_asm.emit('c7 44 24 04 02 01 00 00')
    a2_asm.emit('c7 04 24'); a2_asm.u32(A['LIBC_SO'])
    a2_asm.call_va(PLT_DLOPEN)
    a2_asm.emit('85 c0'); a2_asm.jcc32(0x84, 'vwa_fail')
    a2_asm.emit('c7 44 24 04'); a2_asm.u32(A['LSEEK'])
    a2_asm.emit('89 04 24')
    a2_asm.call_va(PLT_DLSYM)
    a2_asm.emit('85 c0'); a2_asm.jcc32(0x84, 'vwa_fail')
    a2_asm.emit('89 06')

    a2_asm.label('vwa_have_lseek')
    a2_asm.emit('c7 44 24 04 02 00 00 00')
    a2_asm.emit('c7 04 24'); a2_asm.u32(A['SHM_PATH'])
    a2_asm.call_va(PLT_OPEN)
    a2_asm.emit('85 c0'); a2_asm.jcc8(0x78, 'vwa_fail')
    a2_asm.emit('89 c3')

    a2_asm.emit('c7 44 24 08 02 00 00 00')
    a2_asm.emit('c7 44 24 04 00 00 00 00')
    a2_asm.emit('89 1c 24')
    a2_asm.emit('ff 16')
    a2_asm.emit('3d 40 80 00 00'); a2_asm.jcc8(0x7c, 'vwa_close_fail')

    a2_asm.emit('c7 44 24 08 00 00 00 00')
    a2_asm.emit('c7 44 24 04 18 00 00 00')
    a2_asm.emit('89 1c 24')
    a2_asm.emit('ff 16')
    a2_asm.emit('83 f8 18'); a2_asm.jcc8(0x75, 'vwa_close_fail')

    a2_asm.emit('c7 44 24 08 01 00 00 00')
    a2_asm.emit('8d 44 24 10 89 44 24 04 89 1c 24')
    a2_asm.call_va(PLT_WRITE)
    a2_asm.emit('83 f8 01'); a2_asm.jcc8(0x75, 'vwa_close_fail')

    a2_asm.emit('89 1c 24')
    a2_asm.call_va(PLT_CLOSE)
    a2_asm.emit('0f b6 44 24 10 88 46 13 c6 46 14 01')
    a2_asm.emit('b0 01 83 c4 18 5b c3')

    a2_asm.label('vwa_close_fail')
    a2_asm.emit('89 1c 24')
    a2_asm.call_va(PLT_CLOSE)
    a2_asm.label('vwa_fail')
    a2_asm.emit('31 c0 83 c4 18 5b c3')

    a2_asm.label('send_both_notif')
    a2_asm.emit('53 56 83 ec 14')
    a2_asm.emit('8b 5c 24 20 8b 74 24 24')
    a2_asm.emit('89 74 24 04 89 1c 24')
    a2_asm.call_va(FN_CLIENT_SEND)
    a2_asm.emit('89 44 24 0c')
    a2_asm.emit('66 c7 46 0c 02 30')
    a2_asm.emit('c6 46 10 15')
    a2_asm.emit('c6 46 11 0c')
    a2_asm.emit('8b 46 20 85 c0'); a2_asm.jcc8(0x74, 'sbn_send2')
    a2_asm.emit('c6 40 04 01')
    a2_asm.emit('80 38 02'); a2_asm.jcc8(0x75, 'sbn_send2')
    a2_asm.emit('89 74 24 10')
    a2_asm.emit('8b 35'); a2_asm.u32(BSS_G_VOL)
    a2_asm.emit('85 f6'); a2_asm.jcc8(0x74, 'sbn_rest')
    a2_asm.emit('31 c0')
    a2_asm.call('vol_write_atten')
    a2_asm.label('sbn_rest')
    a2_asm.emit('8b 74 24 10')
    a2_asm.label('sbn_send2')
    a2_asm.emit('89 74 24 04 89 1c 24')
    a2_asm.call_va(FN_CLIENT_SEND)
    a2_asm.emit('8b 44 24 0c')
    a2_asm.emit('83 c4 14 5e 5b c3')

    code1 = a1_asm.finish(ext_labels=a2_asm.labels)
    code2 = a2_asm.finish(ext_labels=a1_asm.labels)
    all_labels = {**a1_asm.labels, **a2_asm.labels}
    assert len(code1) <= ONVOL_LEN and len(code2) <= LOGHEALTH_LEN
    return code1.ljust(ONVOL_LEN, b'\x90'), code2.ljust(LOGHEALTH_LEN, b'\x90'), ro1, ro2, all_labels['send_both_notif'], all_labels


def patch_knob_vol3(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    if digest == UPSTREAM_SHA256:
        data = patch_knob(data)
    elif digest != PATCHED_SHA256:
        raise ValueError(f'Unsupported nbt_knob input sha256: {digest}')

    code1, code2, ro1, ro2, send_both_va, _ = build_code()
    out = bytearray(data)

    off_onvol = ONVOL_VA - BASE
    assert out[off_onvol:off_onvol + 18] == bytes.fromhex('5589e581ecd8000000895df48975f8897dfc')
    out[off_onvol:off_onvol + ONVOL_LEN] = code1

    off_lh = LOGHEALTH_VA - BASE
    assert out[off_lh:off_lh + 16] == bytes.fromhex('5589e581ece8000000895df48975f889')
    out[off_lh:off_lh + LOGHEALTH_LEN] = code2

    off_ro1 = RODATA1_VA - BASE
    assert out[off_ro1:off_ro1 + 17] == b'%lu %u %u %d %u\n\x00'
    out[off_ro1:off_ro1 + RODATA1_LEN] = ro1

    off_ro2 = RODATA2_VA - BASE
    assert out[off_ro2:off_ro2 + 37] == b'[Volume] %u of %u%s (%02x %02x: %s)\n\x00'
    out[off_ro2:off_ro2 + RODATA2_LEN] = ro2

    for va, old_hex, new_hex in (
        (0x0805708B, 'c744240c080c0000', 'c744240cffffffff'),
        (0x08057093, 'c744240800000000', 'c7442408ffffffff'),
        (0x0805709B, 'c744240420000000', 'c744240415000000'),
    ):
        off = va - BASE
        ob, nb = bytes.fromhex(old_hex), bytes.fromhex(new_hex)
        assert out[off:off + len(ob)] == ob
        out[off:off + len(nb)] = nb

    call_va = 0x0804FAA6
    off_call = call_va - BASE
    assert out[off_call:off_call + 5] == bytes.fromhex('e8f7160100')
    out[off_call:off_call + 5] = b'\xe8' + struct.pack('<i', send_both_va - (call_va + 5))

    result = bytes(out)
    assert hashlib.sha256(result).hexdigest() == VOL3_SHA256
    return result
