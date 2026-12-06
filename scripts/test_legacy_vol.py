"""Offline regression tests for the legacy CarPlay B8 dynamic volume-to-zero fix (vol1).

Verifies:
  1. Pure-Python version-locked ELF patchers (patch_carplay_dyn_gain & build_vol_watch) fail closed on unknown inputs
     and build valid fixed-size code blocks.
  2. Real POSIX sh execution of scripts/nbt-aa-vol-owner.sh (8 behavioral & safety scenarios,
     including real-car 5-frame steering-wheel hold timing, octal-like timestamps, center-console C01
     detents, stock-audio isolation, reconnect auto-reset, custom curve override, and strict
     non-truncation of the 32832-byte callshm file).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
SH_SCRIPT = SCRIPTS / 'nbt-aa-vol-owner.sh'
sys.path.insert(0, str(SCRIPTS))

import build_vol_watch
import patch_carplay_dyn_gain


def find_sh():
    candidates = []
    if os.name == 'nt':
        pf = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))
        candidates.extend([pf / 'Git/bin/sh.exe', pf / 'Git/usr/bin/sh.exe'])
    which = shutil.which('sh')
    if which:
        candidates.append(Path(which))
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    raise RuntimeError('POSIX sh not found for offline shell tests')


def to_posix(path: Path) -> str:
    s = str(path.resolve()).replace('\\', '/')
    if os.name == 'nt' and len(s) >= 2 and s[1] == ':':
        return '/' + s[0].lower() + s[2:]
    return s


def run_sh_scenario(sh_exe: str, body: str):
    with tempfile.TemporaryDirectory(prefix='nbt-vol-test-') as td:
        t = Path(td)
        pkg = t / 'pkg'; pkg.mkdir()
        rt = t / 'rt'; rt.mkdir()
        st = t / 'st'; st.mkdir()
        shm = t / 'nbt-cp-call'
        shm.write_bytes(b'\x00' * 32832)

        script = (
            f'NBT_VOL_PACKAGE="{to_posix(pkg)}"\n'
            f'NBT_VOL_RUNTIME="{to_posix(rt)}"\n'
            f'NBT_VOL_STATE_DIR="{to_posix(st)}"\n'
            f'NBT_VOL_SHM="{to_posix(shm)}"\n'
            f'. "{to_posix(SH_SCRIPT)}" --test-library\n'
            'vol_init\n'
            + body + '\n'
        )
        res = subprocess.run([sh_exe, '-c', script], capture_output=True, text=True, timeout=30)
        assert res.returncode == 0, f'sh failed rc={res.returncode}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}'
        shm_bytes = shm.read_bytes()
        assert len(shm_bytes) == 32832, f'SHM truncated/resized: got {len(shm_bytes)}'
        assert shm_bytes[:24] == b'\x00' * 24, 'SHM header before offset 24 modified'
        assert shm_bytes[25:] == b'\x00' * (32832 - 25), 'SHM bytes after offset 24 modified'
        return res.stdout, shm_bytes[24]


def test_patcher_guards():
    main_blk, pad1, pad2 = patch_carplay_dyn_gain.build_blocks()
    assert len(main_blk) == 59 and len(pad1) == 14 and len(pad2) == 14
    try:
        patch_carplay_dyn_gain.patch_carplay(b'not-the-upstream-binary')
    except ValueError:
        pass
    else:
        raise AssertionError('patch_carplay must reject unknown input')
    try:
        build_vol_watch.build_vol_watch(b'not-the-upstream-knob')
    except ValueError:
        pass
    else:
        raise AssertionError('build_vol_watch must reject unknown input')
    print('[PASS] ELF patcher guards and fixed-size block generation')


def main():
    raw = SH_SCRIPT.read_bytes()
    assert raw.startswith(b'#!/bin/sh\n') and b'\r' not in raw, 'nbt-aa-vol-owner.sh must be LF-only'
    sh_exe = find_sh()
    chk = subprocess.run([sh_exe, '-n', to_posix(SH_SCRIPT)], capture_output=True, text=True, timeout=15)
    assert chk.returncode == 0, f'sh -n failed: {chk.stderr}'
    print('[PASS] sh -n syntax & LF check')

    test_patcher_guards()

    arm_carplay = (
        'printf "state=running\\nphone=1\\nkind=carplay\\nsession=1\\n" > "$NBT_VOL_STATE_DIR/nbt-aa-state"\n'
        'printf "00b8\\n" > "$NBT_VOL_STATE_DIR/nbt-aa-source"\n'
    )

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
vol_process_line "769.804 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "769.904 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "770.004 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "770.104 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "770.204 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "770.254 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 00 01"
echo "POS=$vol_pos"
''')
    assert 'POS=29' in out and atten == 13, (out, atten)
    print('[PASS] T1: 5-frame (400ms) short press -> exactly 1 step (pos=29/30, atten=13)')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
vol_process_line "009.008 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
vol_process_line "009.050 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 00 01"
vol_process_line "009.089 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
echo "POS=$vol_pos"
''')
    assert 'POS=28' in out and atten == 26, (out, atten)
    print('[PASS] T2: leading-zero timestamps & release clears hold immediately (pos=28/30, atten=26)')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
for s in 100 101 102 103; do
  for d in 0 1 2 3 4 5 6 7 8 9; do
    vol_process_line "${s}.${d}00 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
  done
done
echo "POS=$vol_pos"
''')
    assert 'POS=0' in out and atten == 255, (out, atten)
    print('[PASS] T3: continuous hold glides all 30 steps to exact 0 silence (pos=0, atten=255)')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
for s in 100 101 102 103; do
  for d in 0 1 2 3 4 5 6 7 8 9; do
    vol_process_line "${s}.${d}00 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 01 01"
  done
done
vol_process_line "104.050 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 02 01"
echo "POS=$vol_pos"
''')
    assert 'POS=1' in out and atten == 254, (out, atten)
    print('[PASS] T4: immediate whisper-quiet unmute on Vol+ (pos=1/30, atten=254)')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
vol_process_line "742.015 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
vol_process_line "742.043 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 00 00"
vol_process_line "743.014 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 02"
vol_process_line "745.153 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 02 01"
echo "POS=$vol_pos"
''')
    assert 'POS=28' in out and atten == 26, (out, atten)
    print('[PASS] T5: center console knob 15/0C C01 detents & fast turn -> pos=28/30')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
vol_process_line "300.000 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
vol_process_line "300.200 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
printf "00ea\\n" > "$NBT_VOL_STATE_DIR/nbt-aa-source"
vol_process_line "301.000 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
echo "POS=$vol_pos ACTIVE=$vol_active"
''')
    assert 'POS=30 ACTIVE=0' in out and atten == 0, (out, atten)
    print('[PASS] T6: stock audio 00ea resets atten=0 & ignores keys')

    out, atten = run_sh_scenario(sh_exe, arm_carplay + '''
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do
  vol_process_line "100.100 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
done
printf "state=running\\nphone=1\\nkind=carplay\\nsession=2\\n" > "$NBT_VOL_STATE_DIR/nbt-aa-state"
vol_process_line "102.000 3002->201E 15/02 fkt=401 op=C tx=0 var=2/0 tag=2 len=4: 00 00 00 01"
echo "POS=$vol_pos"
''')
    assert 'POS=30' in out and atten == 0, (out, atten)
    print('[PASS] T7: CarPlay reconnect auto-resets silence to full volume')

    out, atten = run_sh_scenario(sh_exe, '''
printf "255 240 200 140 70 0\\n" > "$NBT_VOL_PACKAGE/vol-curve"
vol_init
''' + arm_carplay + '''
vol_process_line "10.000 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
vol_process_line "10.200 3002->2056 15/0C fkt=C01 op=C tx=0 var=2/0 tag=2 len=2: 01 01"
echo "POS=$vol_pos MAX=$vol_max"
''')
    assert 'POS=3 MAX=5' in out and atten == 140, (out, atten)
    print('[PASS] T8: custom $P/vol-curve override works without re-patching binary')

    print('All legacy dynamic CarPlay volume checks passed.')


if __name__ == '__main__':
    main()
