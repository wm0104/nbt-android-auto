"""Deploy the iDrive plugin to the BMW NBT Emulator (github.com/DAviS0d/BMW-NBT-Emulator) and start it, to test the
menus and pages without a car. Started by build_all.py --emulator <folder>.

The emulator boots the original NBT firmware image in QEMU, with nothing on disk and no network, so nothing can be
installed into it the usual way. Instead this builds a copy of its native-profile image with the plugin inside:

  - the five plugin files (installer/payload/plugin/) go into the image under /boot/aa/NbtAndroidAuto;
  - the startup script copies them to /var/opt/hmi/data/rw/Plugins/NbtAndroidAuto (its RAM disk) right before
    HmiMain3D starts, as the installer does on the car, and creates empty NbtAndroidAutoRT and /fs/ram3 folders;
  - 45 s after the HMI start it copies the plugin's log (/fs/ram3/nbt-aa-plugin.log) and the HMI's trace file into
    the run's serial_com1.log (NBT_AA_PLUGIN_LOG_BEGIN / NBT_OTF_DUMP_BEGIN).

Only the plugin: no service programs, so the page shows no phone session. Nothing in the emulator's folder is
changed: its own tools (tools/inspect_nbt_ifs.py, tools/repack_nbt_ifs.py) build the copy into local/emulator/ of this
repository, and its viewer is started with that image in place of its native one.
"""
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

NATIVE_IFS = "work/bridge-v2/ifs/walthread_keyboard_dma_v2_native.ifs"
RUNNER = "work/graphics-port/hmi-runner"
FILES = ("libNbtAndroidAuto.so", "NbtAndroidAuto.xml", "NbtAndroidAuto_ALL_Texts.zip",
         "NbtAndroidAuto_ALL_Images.zip", "NbtAndroidAuto.manifest")  # manifest last, as the installer does
IMAGE_DIR = "/boot/aa/NbtAndroidAuto"
PLUGIN_DIR = "/var/opt/hmi/data/rw/Plugins/NbtAndroidAuto"
RT_DIR = "/var/opt/hmi/data/rw/NbtAndroidAutoRT"
ANCHOR = b"echo HMI_ORIGINAL_RUN_TEST;"   # in the startup-script record that starts HmiMain3D


def check(emulator):
    """The emulator folder as needed here (cloned with Git LFS: the image is a 134-byte pointer otherwise)."""
    image = emulator / NATIVE_IFS
    for path in (image, emulator / "tools/repack_nbt_ifs.py", emulator / RUNNER / "viewer.py"):
        if not path.is_file():
            raise SystemExit("emulator: %s not found (is %s the BMW-NBT-Emulator folder?)" % (path, emulator))
    if image.stat().st_size < 1024 * 1024:
        raise SystemExit("emulator: %s is only a Git LFS pointer: git lfs pull in %s" % (image, emulator))


def install_commands():
    sources = " ".join("%s/%s" % (IMAGE_DIR, name) for name in FILES)
    return ("echo NBT_AA_PLUGIN_INSTALL; /boot/bin/mkdir -p %s %s /fs/sda1/ram3; "
            "/boot/bin/ln -sP /fs/sda1/ram3 /fs/ram3; /boot/bin/cp %s %s/; /boot/bin/ls -l %s; "
            # the plugin logs to /fs/ram3, the HMI's warnings only reach BMWOTFagent's trace file: both into the
            # serial log once the HMI is up
            "(/boot/bin/sleep 45; echo NBT_AA_PLUGIN_LOG_BEGIN; /boot/bin/ls -l /fs/ram3; "
            "/boot/bin/cat /fs/ram3/nbt-aa-plugin.log; echo NBT_AA_PLUGIN_LOG_END; "
            "echo NBT_OTF_DUMP_BEGIN; /boot/bin/cat /dev/shmem/nbt_otf_agent.bin; echo; echo NBT_OTF_DUMP_END) & "
            % (PLUGIN_DIR, RT_DIR, sources, PLUGIN_DIR, PLUGIN_DIR)).encode("ascii")


def patch_startup(data):
    """Insert the plugin copy into the single startup-script record that starts HmiMain3D."""
    result, offset, patched = bytearray(), 0, 0
    while offset + 4 <= len(data):
        size = struct.unpack_from("<H", data, offset)[0]
        if not size:
            result.extend(data[offset:])
            break
        if size < 4 or offset + size > len(data):
            raise SystemExit("emulator: invalid QNX startup-script record")
        record = data[offset:offset + size]
        if ANCHOR in record:
            if record.count(ANCHOR) != 1 or b"NBT_AA_PLUGIN_INSTALL" in record:
                raise SystemExit("emulator: unexpected HMI start record (image already has the plugin?)")
            record = bytearray(record.replace(ANCHOR, install_commands() + ANCHOR))
            record.extend(b"\0" * (-len(record) % 4))
            if len(record) > 0xffff:
                raise SystemExit("emulator: startup record too long")
            struct.pack_into("<H", record, 0, len(record))
            patched += 1
        result.extend(record)
        offset += size
    if patched != 1:
        raise SystemExit("emulator: expected exactly one HMI start record in the startup script")
    return bytes(result)


def build_image(emulator, plugin, folder):
    """A copy of the emulator's native image with the plugin, in folder/; returns its path."""
    missing = [name for name in FILES if not (plugin / name).is_file()]
    if missing:
        raise SystemExit("emulator: missing in %s: %s" % (plugin, ", ".join(missing)))
    sys.path.insert(0, str(emulator / "tools"))
    from inspect_nbt_ifs import find_imagefs
    from repack_nbt_ifs import repack
    source = emulator / NATIVE_IFS
    data = source.read_bytes()
    entry = next(e for e in find_imagefs(data)["entries"] if e["path"] == "proc/boot/.startupscript")
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "startupscript.bin"
    script.write_bytes(patch_startup(data[entry["absolute_offset"]:entry["absolute_offset"] + entry["size"]]))
    output = folder / "native_aa.ifs"
    output.unlink(missing_ok=True)
    repack(source, output, {"proc/boot/.startupscript": script},
           {"%s/%s" % (IMAGE_DIR.lstrip("/"), name): plugin / name for name in FILES}, add_mode=0o755)
    return output


# the emulator's viewer with our image as its native one (its module constant), as its launcher starts it
VIEWER = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import viewer
viewer.NATIVE_IFS = Path(sys.argv[2])
sys.argv = [viewer.__file__, "--native"]
viewer.main()
"""


def running(emulator):
    sys.path.insert(0, str(emulator / RUNNER))
    from webui import current
    return bool(current()[0])


def start(emulator, image):
    """Start the emulator's viewer on image (in the background: build_all.py ends, the window stays)."""
    runner = emulator / RUNNER
    sys.path.insert(0, str(runner))
    from webui import viewer_python
    python = viewer_python()
    pythonw = python.with_name("pythonw.exe")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.Popen([str(pythonw if pythonw.is_file() else python), "-c", VIEWER, str(runner), str(image)],
                     cwd=str(emulator), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags)
    print("emulator started with", image)
    print("  the entry shows up under ConnectedDrive about 2 minutes after the start (the HMI loads the plugin late)")
    print("  its log: %s (newest run-*), NBT_AA_PLUGIN_LOG_BEGIN after about 45 s"
          % (runner / "runs" / "run-*" / "serial_com1.log"))


def deploy(emulator, plugin, folder):
    """Build the image with the plugin from plugin/ into folder/ and start the emulator on it."""
    emulator = Path(emulator).resolve()
    check(emulator)
    if running(emulator):
        raise SystemExit("emulator: it is running, close its window first (then run again)")
    started = time.monotonic()
    image = build_image(emulator, plugin, folder)
    print("emulator image with the plugin: %s (%d s)" % (image, time.monotonic() - started))
    start(emulator, image)
