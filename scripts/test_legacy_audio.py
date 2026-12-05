"""Run the real shell controller against fake NBT status files and MOST ACKs."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    harness = ROOT / 'scripts/test_legacy_audio.sh'
    owner = ROOT / 'scripts/nbt-aa-audio-owner.sh'
    scratch = Path(tempfile.mkdtemp(prefix='nbt-audio-tests-')).resolve()
    try:
        if os.name == 'nt':
            bash = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/bin/bash.exe'
            command = [str(bash), '--noprofile', '--norc', '-c',
                       'exec bash "$(cygpath -u "$1")" "$(cygpath -u "$2")" "$(cygpath -u "$3")"',
                       'nbt-audio-tests', str(harness), str(owner), str(scratch)]
        else:
            command = ['bash', str(harness), str(owner), str(scratch)]
        subprocess.run(command, check=True, timeout=60, cwd=ROOT)
    finally:
        # This path was created by this test, directly under the OS temp folder.
        if scratch.parent != Path(tempfile.gettempdir()).resolve() or not scratch.name.startswith('nbt-audio-tests-'):
            raise RuntimeError('Refusing to remove an unexpected test directory')
        shutil.rmtree(scratch)


if __name__ == '__main__':
    main()
