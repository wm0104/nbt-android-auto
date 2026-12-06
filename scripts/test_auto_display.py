"""Exercise the real shell controller against its NBT file/log interfaces."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
scratch = Path(tempfile.mkdtemp(prefix='nbt-display-tests-')).resolve()
try:
    args = [str(ROOT / 'scripts/test_auto_display.sh'),
            str(ROOT / 'scripts/nbt-aa-display-owner.sh'),
            str(ROOT / 'scripts/nbt-aa-audio-owner.sh'), str(scratch)]
    if os.name == 'nt':
        bash = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/bin/bash.exe'
        command = [str(bash), '--noprofile', '--norc', '-c',
                   'exec bash "$(cygpath -u "$1")" "$(cygpath -u "$2")" "$(cygpath -u "$3")" "$(cygpath -u "$4")"',
                   'nbt-display-tests', *args]
    else:
        command = ['bash', *args]
    subprocess.run(command, check=True, timeout=60, cwd=ROOT)
finally:
    if scratch.parent != Path(tempfile.gettempdir()).resolve() or not scratch.name.startswith('nbt-display-tests-'):
        raise RuntimeError('Unexpected scratch path')
    shutil.rmtree(scratch)
