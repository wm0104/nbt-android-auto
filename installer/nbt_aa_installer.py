#!/usr/bin/env python3
"""NBT Android Auto installer.

Writes the Android Auto package (service + iDrive "Android Auto" entry under ConnectedDrive) to a BMW NBT head unit over
SSH. The user only enters the head unit's IP address and the root password (and, if the search does not find it, the
address of the car's gateway); nothing is stored on the computer.

What it changes on the head unit (and nothing else):
  /var/opt/hmi/data/rw/NbtAndroidAutoRT/        service binaries, certificates, boot.sh, restart.sh, vid.dpi, logs/,
                                                snapshots/ (written by the "restart" button)
  /var/opt/hmi/data/rw/Plugins/NbtAndroidAuto/  HMI plugin (menu entry)
Every file is written as <name>.tmp, read back and compared byte by byte, and only then renamed into place, so a
running HMI never sees a half-written file. Uninstall removes exactly these two directories. In memory only (gone at the
next reboot): boot.sh's link of the CarPlay call library for natp (/opt/speech/lib/liba2i_client.so), /fs/ram3, /dev/shmem.

GUI:  python3 nbt_aa_installer.py
CLI:  python3 nbt_aa_installer.py --cli install|uninstall|logs|reboot [--host 169.254.199.99] [--gateway 169.254.x.x]
Needs: Python 3.8+ with tkinter (GUI) and paramiko (pip install paramiko). The release builds bundle both.
"""
import argparse
import getpass
import hashlib
import io
import ipaddress
import json
import os
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

try:
    import paramiko
except ImportError:  # shown nicely by the GUI / CLI below
    paramiko = None

_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / 'scripts'
if _SCRIPTS_DIR.is_dir() and str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
try:
    import patch_upstream48_carplay
    import patch_upstream48_knob
except ImportError:
    patch_upstream48_carplay = None
    patch_upstream48_knob = None

APP_NAME = 'NBT CarPlay / Android Auto 中文安装器'
DEFAULT_HOST = '169.254.199.99'
RT_DIR = '/var/opt/hmi/data/rw/NbtAndroidAutoRT'
PLUGIN_DIR = '/var/opt/hmi/data/rw/Plugins/NbtAndroidAuto'


SLOT_FILE = RT_DIR + '/slot'
SLOT_MARK = 'installing'
SLOT_PROVEN = 'proven'
SLOT_LINK = '/fs/ram3/nbt-aa-slot'
SLOT_INFO = '/fs/ram3/nbt-aa-slot-info'


def payload_dir(name='payload'):
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    return base / name


def default_password():
    """Optional build-time local default password (ignored by git, never committed publicly)."""
    p = payload_dir('payload') / '.default_pwd'
    try:
        if p.is_file():
            return p.read_text(encoding='utf-8').strip()
    except OSError:
        pass
    return ''


def available_profiles():
    """Return list of (payload_name, display_label) bundled in this installer."""
    profiles = []
    if (payload_dir('payload_upstream') / 'manifest.json').is_file():
        profiles.append(('payload_upstream', '2026.12.14.48 中文版（上游最新，支持新老 NBT 分流）'))
    if (payload_dir('payload') / 'manifest.json').is_file():
        profiles.append(('payload', '2026.12.04 中文版（早期 001 旧版稳定兜底）'))
    return profiles


# Optional iDrive settings menu entries in .48 NbtAndroidAuto.xml (unchecked = pruned from XML, hidden in iDrive).
# Disassembly-verified: none of these widget IDs are targeted by libNbtAndroidAutoMain.so setProperty().
# Tuple: (opt_key, widget_ids, short_name, gui_label, off_flag_files, rm_flag_files)
MENU_ITEM_SPECS = [
    ('menu_audio_source', ('1118',), '音源模式(F3/F6)',
     '音源模式 F3/F6（老车001走B8无效，无需刷入）', (), ()),
    ('menu_fps30', ('832',), '限制30帧',
     '限制帧率 30 FPS（硬解60帧正常，无需刷入）', (), ('decoder.30fps',)),
    ('menu_vol_popup', ('834',), '音量变化浮窗',
     '音量变化浮窗（老车001无C08信号无效，无需刷入）', ('decoder.novolume',), ()),
    ('menu_restore_src', ('836',), '断开恢复原车音源',
     '断开恢复原车音源（老车B8守护已接管，无需刷入）', (), ()),
    ('menu_auto_open', ('910',), '连接时自动打开',
     '连接时自动打开（启自动进退屏后多余，无需刷入）', (), ()),
    ('menu_trip', ('823', '824', '1011'), '行程/车辆浮窗',
     '行程/车辆浮窗（老车001非必要轮询，无需刷入）', ('trip.off',), ()),
    ('menu_debug', ('831', '833', '835', '1088'), '调试与日志项',
     '软解/帧率监控/隐藏画面/日志（调试项，无需刷入）', (), ('decoder.sw',)),
    ('menu_aa_dpi', ('1104',), 'AA DPI调节',
     'Android Auto DPI（纯CarPlay无用，无需刷入）', (), ()),
]
MENU_OPT_KEYS = tuple(spec[0] for spec in MENU_ITEM_SPECS)

DEFAULT_UPSTREAM_OPTIONS = {
    'most_mode': 'auto',        # 'auto' | '2' | '4'
    'audio_mode': 'upstream',   # 'upstream' (F3/F6) | 'legacy-b8'
    'vol3': False,              # 30-step B8 volume to 0 silence (nbt_knob + nbt_carplay)
    'wheel1': False,            # steering wheel roller + left/right arrows + center panel |<< >>|
    'usbfast': False,           # 4-spot pure USB speedup (~6s faster)
    'display1': False,          # plug/unplug auto CarPlay display
    'menu_audio_source': True,
    'menu_fps30': True,
    'menu_vol_popup': True,
    'menu_restore_src': True,
    'menu_auto_open': True,
    'menu_trip': True,
    'menu_debug': True,
    'menu_aa_dpi': True,
}


def normalize_upstream_options(options=None, most_mode='auto'):
    opts = dict(DEFAULT_UPSTREAM_OPTIONS)
    if most_mode in ('auto', '2', '4'):
        opts['most_mode'] = most_mode
    if options:
        for k in opts:
            if k in options:
                opts[k] = options[k]
    if opts['most_mode'] not in ('auto', '2', '4'):
        opts['most_mode'] = 'auto'
    if opts['audio_mode'] not in ('upstream', 'legacy-b8'):
        opts['audio_mode'] = 'upstream'
    for bkey in ('vol3', 'wheel1', 'usbfast', 'display1') + MENU_OPT_KEYS:
        opts[bkey] = bool(opts[bkey])
    # vol3 30-step attenuation requires B8 channel
    if opts['vol3'] and opts['audio_mode'] != 'legacy-b8':
        opts['audio_mode'] = 'legacy-b8'
    return opts


def hidden_menu_info(opts):
    """Return (hidden_widget_ids_set, hidden_short_names, off_flag_files, rm_flag_files)."""
    hidden_ids = set()
    hidden_names = []
    off_flags = []
    rm_flags = []
    for key, wids, short_name, _label, offs, rms in MENU_ITEM_SPECS:
        if not opts.get(key, True):
            hidden_ids.update(wids)
            hidden_names.append(short_name)
            off_flags.extend(offs)
            rm_flags.extend(rms)
    return hidden_ids, hidden_names, off_flags, rm_flags


def prune_upstream_xml(xml_bytes, hidden_ids):
    """Surgically remove unchecked self-closing menu components from .48 NbtAndroidAuto.xml.
    Preserves exact BMW XML header/models/actions/comments and validates ASCII + well-formed XML."""
    if not hidden_ids:
        return xml_bytes
    text = xml_bytes.decode('ascii')
    id_alt = '|'.join(re.escape(w) for w in sorted(hidden_ids))
    pat = re.compile(r'^[ \t]*<(?:button|checkbox|gauge)\b[^>]*\bid="(?:' + id_alt + r')"[^>]*/>[ \t]*\r?\n?', re.M)
    pruned = pat.sub('', text)
    out = pruned.encode('ascii')
    root = ET.fromstring(out)
    all_ids = [n.get('id') for n in root.iter() if n.get('id') and n.tag != 'property']
    if len(all_ids) != len(set(all_ids)):
        raise InstallError('裁剪菜单 XML 后检测到重复 ID，已中止写入。')
    remaining = {n.get('id') for n in root.iter() if n.tag in ('button', 'checkbox', 'gauge')}
    still = remaining & set(hidden_ids)
    if still:
        raise InstallError('裁剪菜单 XML 失败，未能隐藏组件：%s' % ','.join(sorted(still)))
    for sid in ('40', '42'):
        st = next((s for s in root.iter('hmiState') if s.get('id') == sid), None)
        if st is None or not any(c.tag in ('button', 'checkbox', 'gauge') for c in st.iter()):
            raise InstallError('裁剪菜单 XML 后页面 %s 无可用控件，已中止写入。' % sid)
    return out


def format_upstream_options_summary(opts):
    most_txt = {'auto': 'MOST 自动探测', '2': 'MOST 4.2（老车）', '4': 'MOST 4.4（新款）'}[opts['most_mode']]
    audio_txt = '老车 B8 通道' if opts['audio_mode'] == 'legacy-b8' else '原版 F3 / F6'
    extras = []
    if opts['vol3']:
        extras.append('30档音量静音记忆(vol3)')
    if opts['wheel1']:
        extras.append('方向盘滚轮/面板左右切歌(wheel1)')
    if opts['usbfast']:
        extras.append('纯USB提速(usbfast1)')
    if opts['display1']:
        extras.append('插拔自动进退屏(display1)')
    ext_txt = '、'.join(extras) if extras else '无（纯上游原版行为）'
    _, hidden_names, _, _ = hidden_menu_info(opts)
    menu_txt = ('已精简隐藏 %d 类：%s' % (len(hidden_names), '、'.join(hidden_names))) if hidden_names else '保留原版完整菜单'
    return most_txt, audio_txt, ext_txt, menu_txt


# --------------------------------------------------------------------------------------------------------------------
# texts
T = {
    'host': 'NBT 车机 IP 地址',
    'port': '端口',
    'user': '用户名',
    'password': '密码',
    'install': '安装 / 更新',
    'uninstall': '卸载',
    'logs': '保存诊断日志',
    'reboot': '重启主机',
    'confirm_reboot': '确定通过车辆网关重启 NBT 主机？请确保车辆处于静止安全状态。',
    'intro': '用 ENET 网线连接电脑与车辆，打开点火开关，然后输入车机 IP 地址和 root 密码。',
    'confirm_uninstall': '确定从 NBT 车机移除 CarPlay / Android Auto？',
    'done_install': '安装完成。请长按音量电源键约 30 秒重启 iDrive，然后进入「互联驾驶 → CarPlay / Android Auto」。',
    'done_uninstall': '已卸载。下次重启 iDrive 后，菜单项将消失。',
    'busy': '请稍候…',
    'rebooting': '正在通过车辆网关重启车机…',
    'rebooted': '车机正在重启。',
    'gateway_found': '已找到并保存车辆网关（用于重启系统）：%s',
    'gateway_missing': '未找到车辆网关。请在上方「车辆网关」中填入 IP 地址后重新安装，才能使用菜单中的「重启车机」。网关地址可在 ISTA 或 E-Sys 中查看。',
    'gateway': '车辆网关（用于重启车机）',
    'gateway_search': '搜索',
    'gateway_searching': '正在搜索车辆网关…',
    'gateway_search_found': '已找到车辆网关：%s',
    'gateway_search_none': '未找到车辆网关。请检查 ENET 网线是否连接、点火开关是否打开，也可以手动输入网关地址。',
    'gateway_bad': '车辆网关地址必须是有效的 IPv4 地址：%s',
    'gateway_stored': '已保存车辆网关（用于重启车机）：%s',
    'no_paramiko': '缺少 Python 组件 paramiko，请执行：pip install "paramiko>=3.4,<4"',
    'error': '错误',
}


def tr(key):
    return T[key]

class InstallError(Exception):
    pass


# --------------------------------------------------------------------------------------------------------------------
# SSH access (exec channels only: the NBT's sshd has no reliable SFTP)
class Nbt:
    def __init__(self, host, port, user, password=None, key_file=None, log=print):
        self.log = log
        self.client = paramiko.SSHClient()
        # Lay users cannot verify host keys; the link is a direct cable to the car. The fingerprint is logged.
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            pkey = paramiko.RSAKey.from_private_key_file(key_file) if key_file else None
            self.client.connect(host, port=port, username=user, password=password, pkey=pkey,
                                disabled_algorithms={'pubkeys': ['rsa-sha2-512', 'rsa-sha2-256']} if pkey else None,
                                look_for_keys=False, allow_agent=False, timeout=20, banner_timeout=60,
                                auth_timeout=60)
        except paramiko.AuthenticationException:
            raise InstallError('登录失败，请检查用户名和密码。')
        except paramiko.SSHException as exc:
            if 'host key' in str(exc).lower():
                raise InstallError('NBT 仅支持 ssh-rsa 主机密钥，paramiko %s 已不支持。'
                                   '请安装 3.x 版本：pip install "paramiko>=3.4,<4"' % paramiko.__version__)
            raise InstallError('SSH 连接错误：%s' % exc)
        except (socket.timeout, OSError) as exc:
            raise InstallError('无法连接 %s:%d（%s）。请检查网线、IP 地址和点火开关。'
                               % (host, port, exc))
        key = self.client.get_transport().get_remote_server_key()
        self.log('SSH %s@%s:%d  主机密钥 %s %s' % (user, host, port, key.get_name(),
                                                   hashlib.sha256(key.asbytes()).hexdigest()[:32]))
        self.client.get_transport().set_keepalive(15)

    def close(self):
        self.client.close()

    def run(self, command, stdin=b'', timeout=120, check=True):
        channel = self.client.get_transport().open_session(timeout=20)
        channel.settimeout(timeout)
        channel.exec_command(command)
        if stdin:
            view = memoryview(stdin)
            for offset in range(0, len(view), 32768):
                channel.sendall(view[offset:offset + 32768])
        channel.shutdown_write()
        out, err = bytearray(), bytearray()
        deadline = time.monotonic() + timeout
        while True:
            while channel.recv_ready():
                out.extend(channel.recv(65536))
            while channel.recv_stderr_ready():
                err.extend(channel.recv_stderr(65536))
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            if time.monotonic() > deadline:
                channel.close()
                raise InstallError('操作超时：' + command)
            time.sleep(0.02)
        code = channel.recv_exit_status()
        channel.close()
        if check and code != 0:
            raise InstallError('命令执行失败（%d）：%s\n%s' % (code, command, (err or out).decode('utf-8', 'replace')))
        return code, bytes(out), bytes(err)

    def put(self, data, target, mode):
        """Write data to target atomically: target.tmp, read back, compare, chmod, rename."""
        tmp = target + '.tmp'
        self.run("cat > '%s'" % tmp, stdin=data)
        _, back, _ = self.run("cat '%s'" % tmp)
        if back != data:
            self.run("rm -f '%s'" % tmp, check=False)
            raise InstallError('写入后校验失败：' + target)
        self.run("chmod %s '%s' && mv '%s' '%s'" % (mode, tmp, tmp, target))


# --------------------------------------------------------------------------------------------------------------------
def _crc_table():
    table = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7) if c & 0x80000000 else (c << 1)
        table.append(c & 0xFFFFFFFF)
    return table


_CRC_TABLE = _crc_table()


def posix_cksum(data):
    """The POSIX cksum CRC (what `cksum` prints first): CRC-32/CKSUM over the data and its length."""
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC_TABLE[((crc >> 24) ^ b) & 0xFF]
    n = len(data)
    while n:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC_TABLE[((crc >> 24) ^ (n & 0xFF)) & 0xFF]
        n >>= 8
    return (~crc) & 0xFFFFFFFF


def installed_sums(nbt, targets):
    """{target: (crc, size)} of the files already on the head unit, from one `cksum` call. Empty when the head unit has
    no cksum or its output is not the POSIX form: then every file is written, as before."""
    code, out, _ = nbt.run('cksum ' + ' '.join("'%s'" % t for t in targets) + ' 2>/dev/null', check=False)
    sums = {}
    for line in out.decode('utf-8', 'replace').splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            sums[parts[2]] = (int(parts[0]), int(parts[1]))
    return sums


def load_manifest(payload_name='payload'):
    directory = payload_dir(payload_name)
    manifest_path = directory / 'manifest.json'
    if not manifest_path.exists():
        raise InstallError('缺少安装文件：' + str(manifest_path))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    for entry in manifest['files']:
        data = (directory / entry['source']).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry['sha256']:
            raise InstallError('安装文件已损坏：' + entry['source'])
        entry['data'] = data
    return manifest


def preflight(nbt, log, root):
    code, out, _ = nbt.run('uname -s; uname -m; uname -r', check=False)
    info = out.decode('utf-8', 'replace').split()
    log('系统：' + ' '.join(info))
    if not info or info[0] != 'QNX':
        raise InstallError('车机系统不符合要求，需要 QNX 系统（uname：%s）。' % ' '.join(info))
    checks = [
        ("test -d '%s/var/opt/hmi/data/rw'" % root, 'HMI 数据目录 /var/opt/hmi/data/rw', True),
        ("test -x '%s/opt/mm/bin/NmeCmdLine'" % root, 'Cinemo NmeCmdLine（视频解码器）', True),
        ("test -f '%s/opt/mm/lib/cinemo/cinemo_classes.xml'" % root, 'Cinemo 配置', True),
        ("test -f '%s/opt/sys/lib/libsys_dsi_colibry.so.3'" % root, 'DSI 库（iDrive 旋钮控制）', False),
        ("test -e '%s/dev/DisplayManager:0'" % root, 'DisplayManager', False),
    ]
    for command, what, required in checks:
        ok = nbt.run(command, check=False)[0] == 0
        log(('  正常    ' if ok else ('  缺少    ' if required else '  提示    ')) + what)
        if required and not ok:
            raise InstallError('车机不受支持：未找到 %s。仅支持第一代 NBT。' % what)
    if nbt.run('test -d /opt/hmi/ID5/data/ro/Plugins/NbtAad -o -d /var/opt/hmi/data/rw/Plugins/NbtAad',
               check=False)[0] == 0:
        log('  提示：检测到另一套 Android Auto 程序（NbtAad），请避免同时运行。')
    probe = root + RT_DIR + '/.write-test'
    nbt.run("mkdir -p '%s' '%s'" % (root + RT_DIR, root + PLUGIN_DIR))
    if nbt.run("touch '%s' && rm -f '%s'" % (probe, probe), check=False)[0] != 0:
        raise InstallError('HMI 数据目录为只读，无法安装。')


def find_gateway(nbt_host, timeout=3.0):
    """IP address of the car's gateway (ZGW), or None: HSFZ vehicle identification, a UDP broadcast to port 6811 on
    the ENET link. The page's "Restart system" sends its reset through the gateway, and the head unit cannot find it
    itself (it has no route to the broadcast address), so the installer asks from the laptop."""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect((nbt_host, 9))            # no packet is sent: only picks the interface towards the car
        local = probe.getsockname()[0]
        probe.close()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return None
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((local, 0))
        sock.sendto(struct.pack('>IH', 0, 0x0011),
                    ('169.254.255.255' if local.startswith('169.254.') else '255.255.255.255', 6811))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            sock.settimeout(max(0.1, deadline - time.monotonic()))
            data, sender = sock.recvfrom(512)
            # the answer: u32 length, u16 control, then "DIAGADR..BMWMAC..BMWVIN.."
            if len(data) >= 6 and b'DIAGADR' in data and sender[0] != nbt_host:
                return sender[0]
    except OSError:                             # timeout, no route, blocked by a firewall
        pass
    finally:
        sock.close()
    return None


def _listing(nbt, folder):
    _, out, _ = nbt.run("ls '%s' 2>/dev/null" % folder, check=False)
    return [n for n in out.decode('utf-8', 'replace').split() if n not in ('.', '..') and '/' not in n]


def _slot_state(nbt, root=''):
    running = None
    if not root:
        code, out, _ = nbt.run("cat '%s' 2>/dev/null" % SLOT_INFO, check=False)
        if code == 0:
            for line in out.decode('utf-8', 'replace').splitlines():
                if line.startswith('running='):
                    v = line.split('=', 1)[1].strip().lower()
                    if v in ('a', 'b'):
                        running = v
    code, out, _ = nbt.run("cat '%s' 2>/dev/null" % (root + SLOT_FILE), check=False)
    selected = 'b' if code == 0 and out.decode('utf-8', 'replace').strip().lower().startswith('b') else 'a'
    return running, selected


def _install_plugin_folder_atomic(nbt, log, root, entries, force):
    folder = root + PLUGIN_DIR
    names = sorted(e['path'].split('/')[-1] for e in entries)
    present = _listing(nbt, folder)
    sums = {} if force else installed_sums(nbt, [e['path'] for e in entries])
    if sorted(present) == names and all(
            sums.get(e['path']) == (posix_cksum(e['data']), len(e['data'])) for e in entries):
        for name in names:
            log('  已一致  %-46s' % name)
        return
    staging, old = root + RT_DIR + '/plugin.new', root + RT_DIR + '/plugin.old'
    nbt.run("rm -rf '%s' '%s' && mkdir -p '%s'" % (staging, old, staging))
    for entry in entries:
        name = entry['path'].split('/')[-1]
        log('  写入    %-46s %8d 字节' % (name, len(entry['data'])))
        nbt.put(entry['data'], staging + '/' + name, entry['mode'])
    nbt.run("(test ! -d '%s' || mv '%s' '%s') && mv '%s' '%s' && rm -rf '%s'" % (folder, folder, old, staging, folder, old))
    log('  %s：已原子更新插件加载器与清单' % PLUGIN_DIR)


def detect_most_minor(nbt, log, knob_bin):
    """Read-only passive MOST version probe using `nbt_knob --trace --seconds 2`.
    Never sends any keys, audio, or Bluetooth commands. Returns '4', '2', or None."""
    if not knob_bin:
        return None
    for minor in ('4', '2'):
        log('  正在只读探测车辆 MOST 4.%s 接口（2 秒）...' % minor)
        cmd = (
            "rm -f /fs/ram3/nbt-most-probe.fifo; "
            "NBT_VOL_OFF=1 NBT_MOST_MINOR=%s LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib "
            "'%s' --trace --seconds 2 --fifo /fs/ram3/nbt-most-probe.fifo 2>&1; "
            "rm -f /fs/ram3/nbt-most-probe.fifo" % (minor, knob_bin)
        )
        _, out, _ = _safe_run(nbt, cmd, timeout=10)
        txt = out.decode('utf-8', 'replace')
        if '[MOST] link up' in txt or 'link=up' in txt:
            log('  ✓ 自动探测成功：本车 MOST 接口为 4.%s' % minor)
            return minor
    log('  ! 自动探测未收到 MOST link up（可能点火开关未开或总线休眠），保持当前配置。')
    return None


def _with_temp_ram_knob(nbt, log, fn):
    """Stage pristine nbt_knob in /fs/ram3 (RAM only, zero flash writes), run fn(path), and always remove it."""
    knob_src = payload_dir('payload_upstream') / 'slot/nbt_knob'
    if not knob_src.is_file():
        knob_src = payload_dir('payload') / 'rt/nbt_knob'
    if not knob_src.is_file():
        log('  ! 安装包内未找到只读探测程序 nbt_knob，跳过临时 RAM 探测。')
        return None
    ram_bin = '/fs/ram3/nbt-diag-knob'
    try:
        nbt.put(knob_src.read_bytes(), ram_bin, '700')
        return fn(ram_bin)
    finally:
        _safe_run(nbt, "rm -f '%s' '%s.tmp' /fs/ram3/nbt-most-probe.fifo /fs/ram3/nbt-diag-raw.fifo" % (ram_bin, ram_bin),
                  timeout=10)


PRIVACY_EXCLUDED_NAMES = frozenset({
    'nbt-cp-recents',
    'nbt-cp-favourites',
    'bt-user',
    'bt-audio-restore',
    'bt-own-addr',
    'nbt-bt-own-addr',
})

_RE_VIN = re.compile(r'\b(?:WB[A-Z0-9]|WBS|WBY|LBV|5UX|5YM|4US|3MW)[A-HJ-NPR-Z0-9]{14}\b')
_RE_MAC = re.compile(
    r'(?<![0-9A-Fa-f:])([0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}):[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])'
)
_RE_PHONE = re.compile(r'(?i)((?:number|phone_num|caller|dial|msisdn)[=: ]+)\+?\d[\d\-\s]{5,14}\d')


def sanitize_log_bytes(arcname, data):
    """Basic privacy redaction for shared diagnostic ZIPs while preserving 100% of technical telemetry."""
    low = arcname.lower()
    if not low.endswith(('.log', '.txt', '.xml')) and '/' in arcname and not low.endswith(('compat-profile', 'nbt-aa-state', 'nbt-aa-slot-info')):
        return data
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        text = data.decode('utf-8', 'replace')
    text = _RE_VIN.sub('<VIN_REDACTED>', text)
    text = _RE_MAC.sub(r'\1:**:**:**', text)
    text = _RE_PHONE.sub(r'\1<PHONE_REDACTED>', text)
    return text.encode('utf-8')


def probe_vehicle_recommendation(nbt, log):
    """100% read-only hardware/MOST/firmware probe that recommends New NBT vs Early 001 preset
    without modifying any persistent file or forcing user selection."""
    log('正在只读检测本车硬件、固件与 MOST 接口（零写入车机硬盘）...')
    cmd = (
        "echo '@UNAME@'; uname -a; "
        "echo '@VER@'; cat /etc/version /etc/version.txt /opt/hmi/ID5/data/ro/version* 2>/dev/null | sed 20q; "
        "grep -e 'version' -e 'Version' -e 'NBT' -e 'SW' /fs/sda0/info/manifest_*.xml 2>/dev/null | sed 20q; "
        "echo '@AUDIO@'; ls /dev/a2i* 2>/dev/null; "
        "echo '@SCREEN@'; sloginfo 2>/dev/null | grep -e DisplayManagerScreen -e '1280x480' -e '800x480' | tail -10; "
        "echo '@KNOB_PROC@'; pidin arg 2>/dev/null | grep nbt_knob | grep -v grep; "
        "echo '@KNOB_HEAD@'; sed 80q /fs/ram3/nbt-aa-native/knob.log 2>/dev/null; "
        "echo '@KNOB_TAIL@'; tail -40 /fs/ram3/nbt-aa-native/knob.log 2>/dev/null; "
        "echo '@PLUGIN_OE@'; grep -e 'oe resolve' /fs/ram3/nbt-aa-plugin.log 2>/dev/null | tail -5"
    )
    _, out, _ = _safe_run(nbt, cmd, timeout=20)
    raw = out.decode('utf-8', 'replace')

    def sec(tag):
        m = '@' + tag + '@'
        if m not in raw:
            return ''
        part = raw.split(m, 1)[1]
        for nxt in ('@UNAME@', '@VER@', '@AUDIO@', '@SCREEN@', '@KNOB_PROC@', '@KNOB_HEAD@', '@KNOB_TAIL@', '@PLUGIN_OE@'):
            if nxt != m and nxt in part:
                part = part.split(nxt, 1)[0]
        return part.strip()

    knob_running = bool(sec('KNOB_PROC'))
    knob_txt = sec('KNOB_HEAD') + '\n' + sec('KNOB_TAIL')
    oe_txt = sec('PLUGIN_OE')
    audio_txt = sec('AUDIO')
    screen_txt = sec('SCREEN')
    ver_txt = sec('VER')

    most_minor = None
    most_src = ''
    if knob_running and ('[MOST] link up' in knob_txt or 'link=up' in knob_txt):
        m_ver = re.findall(r'DSYSMOSTServer\s+4\.([24])', knob_txt)
        if m_ver:
            most_minor = m_ver[-1]
            most_src = '来自运行中 nbt_knob（未启动额外 MOST 客户端）'
            log('  ✓ 检测到当前运行 MOST 4.%s（%s）' % (most_minor, most_src))

    if most_minor is None:
        log('  当前未检测到运行中的 MOST 链路，正在 RAM 临时运行只读探测（跑完即删）...')
        most_minor = _with_temp_ram_knob(nbt, log, lambda kb: detect_most_minor(nbt, log, kb))
        if most_minor:
            most_src = 'RAM 临时只读双探测（4.4 / 4.2）'

    has_oe_fail = '-> FAIL' in oe_txt
    has_stereo3 = 'input_stereo_3' in audio_txt
    res_hint = '1280x480 (8.8/10.25寸宽屏)' if '1280' in screen_txt else ('800x480 (6.5寸小屏)' if '800' in screen_txt else '未检出（以实车为准）')
    ver_first = next((ln.strip() for ln in ver_txt.splitlines() if ln.strip()), '未读到版本摘要')[:80]

    if most_minor == '2':
        preset = 'old_001'
        title = '推荐选择：【早期老 NBT（如 001）预设】'
        reason = ('检测到本车为 MOST 4.2 老接口%s；早期 001 车机通常不支持原版 F3/F6 音源，'
                  '建议启用老车 B8 通道 + 30 档动态音量记忆 + 方向盘/面板切歌 + 精简无用菜单。'
                  % ('且无 OE 在线娱乐模块' if has_oe_fail else ''))
    elif most_minor == '4':
        preset = 'new_nbt'
        title = '推荐选择：【新款 / 通用 NBT 原版预设】'
        reason = ('检测到本车为 MOST 4.4 较新接口，建议先用上游原版 F3 / F6 音源与完整设置菜单，'
                  '无需套用 001 老车补丁（若刷完后发现 F3/F6 无声音，再随时导出诊断日志排查）。')
    else:
        preset = 'new_nbt'
        title = '未探测到 MOST 活动总线，建议先试：【新款 / 通用 NBT 原版预设】'
        reason = ('当前 MOST 总线可能处于休眠状态（请确认已打开点火开关且屏幕亮着）。'
                  '建议优先使用默认的「新款 NBT（自动 MOST）」预设试刷；若是 2012–2013 初代 001 老 NBT 可手动切到「早期老 NBT」。')

    details = [
        '• MOST 接口：%s%s' % (('4.' + most_minor) if most_minor else '未响应/休眠', ('（%s）' % most_src) if most_src else ''),
        '• 音频节点：%s' % ('含 input_stereo_3 等 a2i 节点' if has_stereo3 else (audio_txt.replace('\n', ' ')[:60] or '未列出')),
        '• 屏幕特征：%s' % res_hint,
        '• 固件线索：%s' % sanitize_log_bytes('probe.txt', ver_first.encode('utf-8')).decode('utf-8', 'replace'),
    ]
    for d in details:
        log('  ' + d)
    log('  => ' + title)
    return {
        'recommended_preset': preset,
        'most_minor': most_minor,
        'title': title,
        'reason': reason,
        'details': details,
    }


def _apply_most_setting(nbt, log, root, most_mode, knob_bin):
    if root:
        return
    target_file = RT_DIR + '/most-minor'
    if most_mode in ('2', '4'):
        nbt.put((most_mode + '\n').encode('ascii'), target_file, '644')
        log('  已按手动选择写入 MOST 4.%s 配置（most-minor=%s）' % (most_mode, most_mode))
    elif most_mode == 'auto':
        detected = detect_most_minor(nbt, log, knob_bin)
        if detected:
            nbt.put((detected + '\n').encode('ascii'), target_file, '644')
            log('  已写入自动识别的 MOST 4.%s 配置（most-minor=%s）' % (detected, detected))


def _install_slots(nbt, log, manifest, root='', force=False, gateway='', most_mode='auto', options=None):
    opts = normalize_upstream_options(options, most_mode=most_mode)
    most_txt, audio_txt, ext_txt, menu_txt = format_upstream_options_summary(opts)
    hidden_ids, hidden_names, off_flags, rm_flags = hidden_menu_info(opts)
    log('安装包（上游 A/B 槽位全量汉化版）%s，共 %d 个文件' % (manifest.get('version', '?'), len(manifest['files'])))
    log('本次安装配置：%s | 音源：%s | 老车修复/增强：%s' % (most_txt, audio_txt, ext_txt))
    log('车机设置菜单：%s' % menu_txt)
    preflight(nbt, log, root)
    nbt.run("chmod 700 '%s'" % (root + RT_DIR))
    running, selected = _slot_state(nbt, root)
    target = 'b' if running == 'a' else 'a' if running == 'b' else selected
    log('目标槽位：槽位 %s（当前运行：%s）' % (target.upper(), ('槽位 ' + running.upper()) if running else '非槽位/老版'))
    slot_dir = '%s%s/slot-%s' % (root, RT_DIR, target)
    plugin, rest = [], []
    for entry in manifest['files']:
        entry = dict(entry, path=root + entry['target'].replace('{slot}', '%s/slot-%s' % (RT_DIR, target)))
        src = entry.get('source', '')
        if src == 'slot/NbtAndroidAuto.xml' and hidden_ids:
            entry['data'] = prune_upstream_xml(entry['data'], hidden_ids)
            log('  菜单    NbtAndroidAuto.xml 已隐藏 %d 类未勾选设置：%s' % (len(hidden_names), '、'.join(hidden_names)))
        elif src == 'slot/nbt_carplay' and (opts['vol3'] or opts['usbfast']):
            if patch_upstream48_carplay is None:
                raise InstallError('安装包缺少 .48 nbt_carplay 补丁模块。')
            entry['data'] = patch_upstream48_carplay.patch_carplay48(
                entry['data'], dyn_gain=opts['vol3'], usbfast=opts['usbfast'])
            tags = [t for t, on in (('vol3 30档动态静音', opts['vol3']), ('usbfast1 纯USB提速', opts['usbfast'])) if on]
            log('  补丁    nbt_carplay 已应用：%s' % ' + '.join(tags))
        elif src == 'slot/nbt_knob' and (opts['wheel1'] or opts['vol3']):
            if patch_upstream48_knob is None:
                raise InstallError('安装包缺少 .48 nbt_knob 补丁模块。')
            entry['data'] = patch_upstream48_knob.patch_knob48(
                entry['data'], wheel1=opts['wheel1'], vol3=opts['vol3'])
            tags = [t for t, on in (('wheel1 方向盘滚轮/面板切歌', opts['wheel1']), ('vol3 中控/方向盘音量静音记忆', opts['vol3'])) if on]
            log('  补丁    nbt_knob 已应用：%s' % ' + '.join(tags))
        (plugin if entry['path'].startswith(root + PLUGIN_DIR + '/') else rest).append(entry)

    nbt.run("mkdir -p '%s' && touch '%s/%s' && rm -f '%s/%s'" % (slot_dir, slot_dir, SLOT_MARK, slot_dir, SLOT_PROVEN))
    for directory in sorted({e['path'].rsplit('/', 1)[0] for e in rest}):
        nbt.run("mkdir -p '%s'" % directory)
    sums = {} if force else installed_sums(nbt, [e['path'] for e in rest])
    skipped = 0
    for entry in rest:
        name = entry['path'].split('/')[-1]
        if sums.get(entry['path']) == (posix_cksum(entry['data']), len(entry['data'])):
            nbt.run("chmod %s '%s'" % (entry['mode'], entry['path']))
            log('  已一致  %-46s %8d 字节' % (name, len(entry['data'])))
            skipped += 1
            continue
        log('  写入    %-46s %8d 字节' % (name, len(entry['data'])))
        nbt.put(entry['data'], entry['path'], entry['mode'])
    log('  %d / %d 个文件内容一致，已跳过重复写入' % (skipped, len(rest)))

    keep = {e['path'].split('/')[-1] for e in rest if e['path'].startswith(slot_dir + '/')} | {SLOT_MARK, 'version'}
    for name in _listing(nbt, slot_dir):
        if name not in keep:
            nbt.run("rm -rf '%s/%s'" % (slot_dir, name), check=False)

    nbt.put(('%s\n' % manifest.get('version', '?')).encode('ascii'), slot_dir + '/version', '644')
    nbt.run("rm -f '%s/%s' '%s/unproven'" % (slot_dir, SLOT_MARK, slot_dir))
    nbt.put(b'', slot_dir + '/' + SLOT_PROVEN, '644')
    nbt.put((target + '\n').encode('ascii'), root + SLOT_FILE, '644')
    log('槽位 %s 写入并校验完成（已跳过开机 2 分钟稳定性自检红字提示）。' % target.upper())

    _install_plugin_folder_atomic(nbt, log, root, plugin, force)

    # Clean up legacy single-folder runtime files when switching from old layout (keep gateway/most-minor/logs/settings)
    legacy_names = sorted({e['path'].split('/')[-1] for e in rest if e['path'].startswith(slot_dir + '/')}
                          | {'VERSION'})
    nbt.run("cd '%s' && rm -f %s" % (root + RT_DIR, ' '.join("'%s'" % n for n in legacy_names)), check=False)

    # Apply selected opt-in legacy companion scripts & configs cleanly (remove when unselected)
    compat_root = payload_dir('payload_upstream') / 'compat'
    rt_root = root + RT_DIR
    need_audio_lib = (opts['audio_mode'] == 'legacy-b8') or opts['display1']
    if need_audio_lib:
        audio_sh_path = compat_root / 'audio-owner.sh'
        if not audio_sh_path.is_file():
            raise InstallError('安装包缺少 compat/audio-owner.sh。')
        nbt.put(audio_sh_path.read_bytes().replace(b'\r\n', b'\n'), rt_root + '/audio-owner.sh', '700')
    else:
        nbt.run("rm -f '%s/audio-owner.sh'" % rt_root, check=False)

    if opts['audio_mode'] == 'legacy-b8':
        nbt.put(b'legacy-b8\n', rt_root + '/audio-profile', '644')
        nbt.run("rm -f '%s/audio-source'" % rt_root, check=False)
        log('  已启用老车 B8 通道（audio-owner.sh + audio-profile=legacy-b8）')
    else:
        nbt.run("rm -f '%s/audio-profile'" % rt_root, check=False)
        log('  已使用上游原版音源方案（F3 / F6，未启用老车 B8 通道）')
    if not opts['vol3']:
        nbt.run("rm -f '%s/vol-pos'" % rt_root, check=False)

    if opts['wheel1']:
        nbt.put(b'prev-first\n', rt_root + '/wheel-controls', '644')
        log('  已启用老车方向盘滚轮与中控左右切歌（wheel-controls=prev-first）')
    else:
        nbt.run("rm -f '%s/wheel-controls'" % rt_root, check=False)

    if opts['display1']:
        disp_sh_path = compat_root / 'display-owner.sh'
        if not disp_sh_path.is_file():
            raise InstallError('安装包缺少 compat/display-owner.sh。')
        nbt.put(disp_sh_path.read_bytes().replace(b'\r\n', b'\n'), rt_root + '/display-owner.sh', '700')
        nbt.put(b'connect\n', rt_root + '/display-profile', '644')
        log('  已启用插拔手机自动进退 CarPlay 屏（display-owner.sh + display-profile=connect）')
    else:
        nbt.run("rm -f '%s/display-owner.sh' '%s/display-profile'" % (rt_root, rt_root), check=False)

    for fname in off_flags:
        nbt.put(b'', rt_root + '/' + fname, '644')
    if rm_flags:
        nbt.run("rm -f %s" % ' '.join("'%s/%s'" % (rt_root, f) for f in rm_flags), check=False)

    hidden_keys = [k for k in MENU_OPT_KEYS if not opts.get(k, True)]
    profile_desc = 'most=%s audio=%s vol3=%d wheel1=%d usbfast=%d display1=%d hidden=%s\n' % (
        opts['most_mode'], opts['audio_mode'], int(opts['vol3']), int(opts['wheel1']),
        int(opts['usbfast']), int(opts['display1']), ','.join(hidden_keys) or 'none')
    nbt.put(profile_desc.encode('ascii'), rt_root + '/compat-profile', '644')

    _apply_most_setting(nbt, log, root, opts['most_mode'], slot_dir + '/nbt_knob')
    if not root:
        nbt.run("rm -f '%s/%s'" % (SLOT_LINK, SLOT_MARK), check=False)
    dpi = root + RT_DIR + '/vid.dpi'
    nbt.run("test -f '%s' || echo 100 > '%s'" % (dpi, dpi))
    nbt.run("rm -f '%s/disabled'" % (root + RT_DIR))
    if not root:
        gateway_file = RT_DIR + '/gateway'
        if gateway:
            nbt.put((gateway + '\n').encode('ascii'), gateway_file, '644')
            log(tr('gateway_stored') % gateway)
        elif nbt.run("test -s '%s'" % gateway_file, check=False)[0] != 0:
            found_gw = find_gateway(nbt.client.get_transport().getpeername()[0])
            if found_gw:
                nbt.put((found_gw + '\n').encode('ascii'), gateway_file, '644')
                log(tr('gateway_found') % found_gw)
            else:
                log(tr('gateway_missing'))
    if nbt.run("test -d '%s/var/opt/hmi/data/rw/Plugins/NbtSportGauges'" % root, check=False)[0] == 0:
        log('  提示：检测到车机存在 M 性能仪表目录（已完整保留不动）。')
    _, out, _ = nbt.run("ls -l '%s' '%s' '%s'" % (root + RT_DIR, slot_dir, root + PLUGIN_DIR), check=False)
    log(out.decode('utf-8', 'replace').rstrip())
    log(tr('done_install'))


def install(nbt, log, root='', force=False, gateway='', payload_name='payload', most_mode='auto', options=None):
    manifest = load_manifest(payload_name)
    if manifest.get('layout') == 'slots':
        _install_slots(nbt, log, manifest, root=root, force=force, gateway=gateway,
                       most_mode=most_mode, options=options)
        return

    log('安装包（早期 001 老 NBT 兼容版）%s，共 %d 个文件' % (manifest.get('version', '?'), len(manifest['files'])))
    preflight(nbt, log, root)
    nbt.run("chmod 700 '%s'" % (root + RT_DIR))

    # If switching back from upstream A/B slots to legacy single-folder layout, clean slot artifacts first
    has_slots = nbt.run("test -d '%s/slot-a' -o -d '%s/slot-b' -o -f '%s/slot'"
                        % (root + RT_DIR, root + RT_DIR, root + RT_DIR), check=False)[0] == 0
    if has_slots:
        log('检测到车机之前安装过上游 A/B 槽位版，正在自动清理槽位残留（保留网关与个人设置）...')
        if not root:
            nbt.run('slay -f -Q -s TERM native_service nbt_cluster 2>/dev/null', check=False)
            nbt.run("rm -rf '%s' '%s'" % (SLOT_LINK, SLOT_INFO), check=False)
        nbt.run("rm -rf '%s/slot-a' '%s/slot-b' '%s/slot' '%s'"
                % (root + RT_DIR, root + RT_DIR, root + RT_DIR, root + PLUGIN_DIR), check=False)
        nbt.run("mkdir -p '%s'" % (root + PLUGIN_DIR))

    # the manifest of the plugin goes last: the HMI must never see a half package
    files = sorted(manifest['files'], key=lambda e: e['target'].endswith('.manifest'))
    for directory in sorted({(root + e['target']).rsplit('/', 1)[0] for e in files}):
        nbt.run("mkdir -p '%s'" % directory)     # every target directory exists before the first write
    # files whose content is already on the head unit are not written again (same CRC and size as `cksum` reports;
    # --force writes everything)
    sums = {} if force else installed_sums(nbt, [root + e['target'] for e in files])
    skipped = 0
    for entry in files:
        target = root + entry['target']
        name = entry['target'].split('/')[-1]
        if sums.get(target) == (posix_cksum(entry['data']), len(entry['data'])):
            nbt.run("chmod %s '%s'" % (entry['mode'], target))
            log('  已一致  %-46s %8d 字节' % (name, len(entry['data'])))
            skipped += 1
            continue
        log('  写入    %-46s %8d 字节' % (name, len(entry['data'])))
        nbt.put(entry['data'], target, entry['mode'])
    log('  %d / %d 个文件内容一致，已跳过重复写入' % (skipped, len(files)))
    dpi = root + RT_DIR + '/vid.dpi'
    nbt.run("test -f '%s' || echo 100 > '%s'" % (dpi, dpi))
    nbt.run("rm -f '%s/disabled'" % (root + RT_DIR))
    if any(e['target'].endswith('/nbt_reset') for e in files) and not root:
        # an address the user gave wins (it also replaces a stored one); else a stored one stays; else the search
        gateway_file = RT_DIR + '/gateway'
        if gateway:
            nbt.put((gateway + '\n').encode('ascii'), gateway_file, '644')
            log(tr('gateway_stored') % gateway)
        elif nbt.run("test -s '%s'" % gateway_file, check=False)[0] != 0:
            gateway = find_gateway(nbt.client.get_transport().getpeername()[0])
            if gateway:
                nbt.put((gateway + '\n').encode('ascii'), gateway_file, '644')
                log(tr('gateway_found') % gateway)
            else:
                log(tr('gateway_missing'))
    nbt.run("echo '%s' > '%s/VERSION'" % (manifest.get('version', '?'), root + RT_DIR))
    if most_mode in ('2', '4'):
        _apply_most_setting(nbt, log, root, most_mode, RT_DIR + '/nbt_knob')
    apply_sport_gauges_coexistence(nbt, log, root)
    _, out, _ = nbt.run("ls -l '%s' '%s'" % (root + RT_DIR, root + PLUGIN_DIR), check=False)
    log(out.decode('utf-8', 'replace').rstrip())
    log(tr('done_install'))


def apply_sport_gauges_coexistence(nbt, log, root=''):
    """If M 性能仪表 (NbtSportGauges) is already installed, keep shared EARLYVIDEO (1024)
    coexistence working automatically without requiring the user to re-run the gauge installer."""
    sport_dir = root + '/var/opt/hmi/data/rw/Plugins/NbtSportGauges'
    wrapper = sport_dir + '/nbt_decoder_wrapper.sh'
    if nbt.run("test -r '%s'" % wrapper, check=False)[0] != 0:
        return
    log('  检测到车机已安装 M 性能仪表，正在自动配置双插件共存路由...')
    rt = root + RT_DIR
    dec = rt + '/nbt_decoder'
    dec_bak = rt + '/nbt_decoder.bak'
    rc, head, _ = nbt.run("dd if='%s' bs=4 count=1 2>/dev/null" % dec, check=False)
    rc_sz, sz_out, _ = nbt.run("ls -ln '%s' 2>/dev/null" % dec, check=False)
    dec_size = 0
    if rc_sz == 0:
        parts = sz_out.decode('ascii', 'replace').split()
        if len(parts) >= 5 and parts[4].isdigit():
            dec_size = int(parts[4])
    if rc == 0 and head.startswith(b'\x7fELF') and dec_size >= 1000000:
        nbt.run("cp -f '%s' '%s.tmp' && chmod 700 '%s.tmp' && mv -f '%s.tmp' '%s'"
                % (dec, dec_bak, dec_bak, dec_bak, dec_bak))
        nbt.run("cp -f '%s' '%s.tmp' && chmod 700 '%s.tmp' && mv -f '%s.tmp' '%s'"
                % (wrapper, dec, dec, dec, dec))
        nbt.run("rm -f '%s/decoder.sw' '%s/sport_added_sw'" % (rt, sport_dir), check=False)
        log('    ✓ 已备份原版解码器 (nbt_decoder.bak) 并启用共享视频路由')
    else:
        log('    ! 跳过解码器包装（未检测到有效 ELF，保持原样）')

    sport_ns = sport_dir + '/sport_native_service'
    ns = rt + '/native_service'
    ns_bak = rt + '/native_service.bak-sport'
    if nbt.run("test -x '%s'" % sport_ns, check=False)[0] == 0:
        already_v1 = nbt.run("grep -q 'sport\\.owner-v1' '%s' 2>/dev/null" % ns, check=False)[0] == 0
        if not already_v1:
            rc_ns, head_ns, _ = nbt.run("dd if='%s' bs=4 count=1 2>/dev/null" % ns, check=False)
            rc_sp, head_sp, _ = nbt.run("dd if='%s' bs=4 count=1 2>/dev/null" % sport_ns, check=False)
            if rc_ns == 0 and head_ns.startswith(b'\x7fELF') and rc_sp == 0 and head_sp.startswith(b'\x7fELF'):
                nbt.run("cp -f '%s' '%s.tmp' && chmod 700 '%s.tmp' && mv -f '%s.tmp' '%s'"
                        % (ns, ns_bak, ns_bak, ns_bak, ns_bak))
                nbt.run("cp -f '%s' '%s.tmp' && chmod 700 '%s.tmp' && mv -f '%s.tmp' '%s'"
                        % (sport_ns, ns, ns, ns, ns))
                log('    ✓ 已启用共享协调服务（原版已备份至 native_service.bak-sport）')
    log('  ✓ M 性能仪表共存配置完成（重启车机后 CarPlay 与仪表自动共存）')


def uninstall(nbt, log, root=''):
    preflight_root = root + '/var/opt/hmi/data/rw'
    if nbt.run("test -d '%s'" % preflight_root, check=False)[0] != 0:
        raise InstallError('未找到 HMI 数据目录。')
    nbt.run("test -d '%s' && touch '%s/disabled'" % (root + RT_DIR, root + RT_DIR), check=False)
    if not root:
        log('  正在停止 CarPlay / Android Auto 服务')
        nbt.run('slay -f -Q -s TERM native_service', check=False)
        nbt.run('slay -f -Q -s TERM nbt_cluster', check=False)     # hides its cluster graphics on exit
        time.sleep(3)
    for directory in (PLUGIN_DIR, RT_DIR):
        nbt.run("rm -r '%s'" % (root + directory), check=False)
        still = nbt.run("test -e '%s'" % (root + directory), check=False)[0] == 0
        log('  %s %s' % ('移除失败' if still else '已移除', directory))
        if still:
            raise InstallError('无法移除：' + directory)
    log(tr('done_uninstall'))


def _probe_gateway_reachable(host, gateway=''):
    gw = gateway.strip() if gateway else ''
    if not gw:
        gw = find_gateway(host, timeout=1.5) or ''
    if not gw:
        return '', False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        sock.connect((gw, 6801))
        return gw, True
    except OSError:
        return gw, False
    finally:
        sock.close()


def _preflight_diag_probe(nbt, host, gateway='', root=''):
    """4-layer read-only preflight check:
    1) Link & gateway, 2) Plugin install/load/daemons, 3) USB iPhone & CarPlay screen state, 4) Control/audio readiness.
    """
    ram_rt = '/fs/ram3/nbt-aa-native'
    gw_ip, gw_ok = _probe_gateway_reachable(host, gateway)
    cmd = (
        "echo '@INSTALLED@'; (test -f '%s/VERSION' -o -f '%s/slot-a/version' -o -f '%s/slot-b/version') && test -f '%s/libNbtAndroidAuto.so' && echo YES || echo NO; "
        "echo '@LAYOUT@'; if test -f '%s/slot-a/version' -o -f '%s/slot-b/version'; then echo UPSTREAM_AB; elif test -f '%s/VERSION'; then echo ZH_LEGACY; else echo UNKNOWN; fi; "
        "echo '@SLOT_VER@'; cat '%s' '%s/slot' '%s/slot-a/version' '%s/slot-b/version' '%s/VERSION' 2>/dev/null; echo ''; "
        "echo '@PLUGIN_LOADED@'; pidin -p HmiMain3D mem 2>/dev/null | grep -q NbtAndroidAuto && echo YES || echo NO; "
        "echo '@NBTAAD@'; (test -d '%s/var/opt/hmi/data/rw/Plugins/NbtAad' -o -d /opt/hmi/ID5/data/ro/Plugins/NbtAad) && echo YES || echo NO; "
        "echo '@PROCS@'; pidin arg 2>/dev/null | grep -e native_service -e nbt_knob -e audio-owner -e display-owner -e nbt_decoder -e nbt_carplay | grep -v grep; "
        "echo '@USB_APPLE@'; usb -v 2>/dev/null | grep -e '0x05ac' -e 'Apple' -e 'iPhone' | sed 10q; "
        "echo '@STATE@'; cat /fs/ram3/nbt-aa-state 2>/dev/null; echo ''; "
        "echo '@HIDDEN@'; test -e /fs/ram3/nbt-aa-hidden && echo YES || echo NO; "
        "echo '@HWFAIL@'; test -e '%s/decoder.hwfail' && echo YES || echo NO; "
        "echo '@CP_LAST@'; f=`ls -t '%s'/carplay-*.log 2>/dev/null | sed 1q`; "
        "if test -n \"$f\"; then tail -30 \"$f\" 2>/dev/null; fi"
        % (root + RT_DIR, root + RT_DIR, root + RT_DIR, root + PLUGIN_DIR,
           root + RT_DIR, root + RT_DIR, root + RT_DIR,
           SLOT_INFO, root + RT_DIR, root + RT_DIR, root + RT_DIR, root + RT_DIR,
           root, ram_rt, ram_rt)
    )
    _, out, _ = nbt.run(cmd, check=False, timeout=20)
    raw = out.decode('utf-8', 'replace')

    def section(tag):
        marker = '@' + tag + '@'
        if marker not in raw:
            return ''
        part = raw.split(marker, 1)[1]
        for nxt in ('@INSTALLED@', '@LAYOUT@', '@SLOT_VER@', '@PLUGIN_LOADED@', '@NBTAAD@', '@PROCS@', '@USB_APPLE@', '@STATE@', '@HIDDEN@', '@HWFAIL@', '@CP_LAST@'):
            if nxt != marker and nxt in part:
                part = part.split(nxt, 1)[0]
        return part.strip()

    procs = section('PROCS')
    usb_apple_txt = section('USB_APPLE')
    cp_last = section('CP_LAST')
    layout = section('LAYOUT') or 'UNKNOWN'
    st = {
        'gateway_ip': gw_ip,
        'gateway_ok': gw_ok,
        'installed': section('INSTALLED') == 'YES',
        'layout': layout,
        'slot_ver': ' | '.join(ln.strip() for ln in section('SLOT_VER').splitlines() if ln.strip()),
        'plugin_loaded': section('PLUGIN_LOADED') == 'YES',
        'has_nbtaad': section('NBTAAD') == 'YES',
        'proc_ns': 'native_service' in procs,
        'proc_knob': 'nbt_knob' in procs,
        'proc_audio': 'audio-owner' in procs,
        'proc_display': 'display-owner' in procs,
        'proc_dec': 'nbt_decoder' in procs,
        'proc_cp': 'nbt_carplay' in procs,
        'usb_apple': bool(usb_apple_txt),
        'state_text': section('STATE'),
        'hidden': section('HIDDEN') == 'YES',
        'hwfail': section('HWFAIL') == 'YES',
        'cp_has_video': any(k in cp_last.lower() for k in ('keyframe', 'first frame', '1280x480', '800x480', 'video:')),
    }

    if not st['usb_apple'] and not st['proc_cp']:
        st['phone_verdict'] = '未检测到 iPhone（未插线，或车机 USB 根本未识别到手机）'
    elif st['usb_apple'] and not st['proc_cp']:
        st['phone_verdict'] = 'USB 已识别 iPhone，但 CarPlay 进程未启动（可能刚插上还在等待，或 native_service/iPod 占用异常）'
    elif st['hwfail']:
        st['phone_verdict'] = 'CarPlay 已启动，但硬件视频解码失败（可能黑屏或 6.5 寸小屏 800x480 分辨率冲突）'
    elif st['proc_cp'] and st['hidden']:
        st['phone_verdict'] = 'CarPlay 已连上，但窗口处于隐藏状态（进不去界面：未切屏、未加载插件或处于原车页面）'
    elif st['proc_cp'] and not st['hidden']:
        st['phone_verdict'] = 'CarPlay 已连上且画面窗口处于显示状态（已进入界面）'
    else:
        st['phone_verdict'] = '状态未知，请查看完整日志'
    return st


def _analyze_control_and_audio(st, knob_text, live_knob_text, audio_text, carplay_text, record_knob,
                               plugin_text='', decoder_text='', detected_most=None, meta=None,
                               raw_trace_text='', fwd_delta=0):
    """Cross-car 6-point diagnostic analyzer based on real-car verified failure modes:
    1) Entry/XML/OE takeover, 2) MOST 4.2 vs 4.4 link + passive probe, 3) Controller protocol (E5/01 vs E5/03) & tilts,
    4) Control forwarding to CarPlay input.fifo, 5) Audio source (F3/F6/B8) & drop rate, 6) Video resolution & window."""
    meta = meta or {}
    # MOST version & link state
    m_ver = re.findall(r'DSYSMOSTServer\s+([0-9]+\.[0-9]+)', knob_text)
    most_opened = m_ver[-1] if m_ver else '?'
    link_state = 'unknown'
    fwd_cnt, drop_cnt = None, None
    for m in re.finditer(r'link=(\w+)\s+forwarded=(\d+)\s+dropped=(\d+)', knob_text):
        link_state = m.group(1)
        fwd_cnt = int(m.group(2))
        drop_cnt = int(m.group(3))
    if link_state == 'unknown' and '[MOST] link up' in knob_text:
        link_state = 'up'

    # Controller protocol detection (old E5/01 C10/C20 vs newer E5/03 C46/C47)
    combined_knob = knob_text + '\n' + raw_trace_text
    has_e501 = 'E5/01' in combined_knob or 'fkt=C10' in combined_knob or 'fkt=C20' in combined_knob
    has_e503 = 'E5/03' in combined_knob or 'fkt=C46' in combined_knob or 'fkt=C47' in combined_knob
    ctrl_proto = 'E5/01老协议(C10/C20)' if has_e501 else ('E5/03新协议(C46/C47)' if has_e503 else '未观测到')

    live_lines = live_knob_text.splitlines() if record_knob else []
    raw_knob_cnt = sum(1 for ln in live_lines if any(k in ln for k in (
        'fkt=C10', 'fkt=C20', 'fkt=C46', 'fkt=C47', 'ROTARY', 'PUSH', 'TILT_', '[Knob->AA]', '[Wheel', '[Panel]', '[Vol]')))
    raw_trace_frames = sum(1 for ln in raw_trace_text.splitlines() if ' fkt=' in ln) if raw_trace_text else 0
    tilt_cnt = sum(1 for ln in live_lines if 'TILT_' in ln)
    ignored_offscreen = sum(1 for ln in live_lines if 'ignored: Android Auto page not on screen' in ln)
    ignored_wrong_ctrl = sum(1 for ln in live_lines if "ignored: not the controller's" in ln)
    cp_fifo_ready = 'input: key lines from' in carplay_text

    # Control verdict (specifically whether CarPlay receives control, not just stock iDrive)
    most_hint = ''
    if detected_most:
        most_hint = ' [实测本车支持 MOST 4.%s! 请切换 MOST 4.%s 重刷]' % (detected_most, detected_most)
    if not st['proc_knob']:
        if raw_trace_frames > 0:
            ctrl_msg = ('【nbt_knob 未运行，但 RAM 临时只读录制已抓到 %d 条原始 MOST 报文（协议=%s）】%s'
                        % (raw_trace_frames, ctrl_proto, most_hint))
        else:
            ctrl_msg = '【未运行】nbt_knob 未运行（可能未安装/未重启）。%s' % most_hint
    elif link_state in ('down', 'detached'):
        extra_raw = ('；RAM 临时探测抓到 %d 条原始帧' % raw_trace_frames) if raw_trace_frames else ''
        ctrl_msg = ('【MOST 总线未通】当前尝试 MOST %s 但 link=%s（旋钮/长按BACK全失灵%s）。%s'
                    % (most_opened, link_state, extra_raw, most_hint))
    elif record_knob:
        effective_events = raw_knob_cnt + max(0, fwd_delta)
        if effective_events == 0:
            ctrl_msg = ('【15 秒内未录到旋钮操作】MOST %s link=%s（协议=%s，累计 forwarded=%s；若录制期间确实拧了旋钮请把 ZIP 发开发者分析）。%s'
                        % (most_opened, link_state, ctrl_proto, str(fwd_cnt) if fwd_cnt is not None else '?', most_hint))
        elif not st['proc_cp']:
            ctrl_msg = '【未连 CarPlay，仅测到原车旋钮】MOST %s link=%s 协议=%s，收到 %d 条原车报文（未运行 CarPlay，无法验证转发）。' % (most_opened, link_state, ctrl_proto, effective_events)
        elif ignored_offscreen > 0 or ignored_wrong_ctrl > 0 or st['hidden']:
            ctrl_msg = ('【只动了原车，未控制到 CarPlay！】MOST %s 协议=%s，收到 %d 条原车旋钮（拨动=%d），'
                        '但被拦下/窗口未进前台（未在前台拦截=%d、控制器地址不匹配=%d、累计 forwarded=%s）。'
                        % (most_opened, ctrl_proto, effective_events, tilt_cnt, ignored_offscreen, ignored_wrong_ctrl,
                           str(fwd_cnt) if fwd_cnt is not None else '?'))
        elif not cp_fifo_ready or (drop_cnt and not fwd_cnt):
            ctrl_msg = ('【CarPlay 接收管道未接通】MOST %s 协议=%s，原车旋钮收到 %d 条，但 CarPlay 未连上 input.fifo'
                        '（forwarded=%s, dropped=%s）。'
                        % (most_opened, ctrl_proto, effective_events,
                           str(fwd_cnt) if fwd_cnt is not None else '?',
                           str(drop_cnt) if drop_cnt is not None else '?'))
        else:
            ctrl_msg = ('【控制链路通畅】MOST %s link=%s 协议=%s，15秒收到 %d 条（拨动=%d，转发增量=%d）→ 已转发至 CarPlay input.fifo'
                        '（累计 forwarded=%s, dropped=%s）。'
                        % (most_opened, link_state, ctrl_proto, raw_knob_cnt, tilt_cnt, max(0, fwd_delta),
                           str(fwd_cnt) if fwd_cnt is not None else '?',
                           str(drop_cnt) if drop_cnt is not None else '?'))
    else:
        ctrl_msg = ('MOST %s link=%s 协议=%s（未做15秒录制；累计 forwarded=%s, dropped=%s, CarPlay FIFO=%s）。%s'
                    % (most_opened, link_state, ctrl_proto,
                       str(fwd_cnt) if fwd_cnt is not None else '?',
                       str(drop_cnt) if drop_cnt is not None else '?',
                       '已就绪' if cp_fifo_ready else '未就绪/未连手机', most_hint))

    # Audio verdict (source switch F3/F6/B8 + actual a2i output + exact frame drop rate + saved volume)
    src_matches = re.findall(r'\[Source\]\s+[0-9A-Fa-f]{2}\s+->\s+([0-9A-Fa-f]{2})', knob_text)
    last_src = src_matches[-1].upper() if src_matches else '?'
    live_src = (meta.get('nbt-aa-source') or '').strip().lower()
    b8_ok = ('B8 acquired' in audio_text) or ('build handle 7B01: done' in knob_text) or (live_src == '00b8')
    b8_mode = (meta.get('audio-profile') == 'legacy-b8') or st.get('layout') == 'ZH_LEGACY' or b8_ok
    if live_src == '00b8' or b8_ok:
        display_src = '00B8 (老车B8通道)'
    elif live_src and live_src != 'none':
        display_src = live_src.upper()
    else:
        display_src = last_src
    src_fail = re.findall(r'switch to ([A-Za-z0-9]+) requested.*FAILED', knob_text)
    err42 = re.findall(r'build handle [0-9A-Fa-f]+: ERROR \d+', knob_text)
    a2i_m = re.findall(r'main output\s+(\S+)\s+open', carplay_text)
    a2i_out = a2i_m[-1] if a2i_m else ('已打开' if any(k in carplay_text.lower() for k in ('input_stereo_3', 'input_multich_0', 'input_stereo_1', 'a2i')) else '未见输出')
    drop_m = re.findall(r'in\s+(\d+)\s+out\s+(\d+)\s+queued\s+\d+\s+dry\s+\d+\s+dropped\s+(\d+)\s+frames', carplay_text)
    drop_desc = ''
    if drop_m:
        fin, fout, fdrop = (int(x) for x in drop_m[-1])
        pct = (100.0 * fdrop / fin) if fin > 0 else 0.0
        drop_desc = ' | 音频丢帧=%d/%d (%.1f%%)' % (fdrop, fin, pct)
    vol_desc = (' | 记忆音量档位=%s' % meta['vol-pos']) if meta.get('vol-pos') else ''
    fail_parts = []
    if src_fail:
        fail_parts.append('切换失败:%s' % ','.join(sorted(set(src_fail))))
    if err42:
        fail_parts.append(err42[-1])
    fail_desc = (' [!] %s' % '; '.join(fail_parts)) if fail_parts else ''
    if not st['proc_cp']:
        audio_msg = '当前未运行 CarPlay（车机音源=%s%s%s）。' % (display_src, vol_desc, fail_desc)
    elif b8_mode:
        audio_msg = '车机音源=%s | B8切入=%s | 输出=%s%s%s%s' % (
            display_src, '成功' if b8_ok else '未确认', a2i_out, drop_desc, vol_desc, fail_desc)
    else:
        audio_msg = '车机音源=%s | 输出=%s%s%s' % (display_src, a2i_out, drop_desc, fail_desc)

    # Entry / XML / OE takeover verdict
    entry_notes = []
    if 'oe resolve:' in plugin_text and '-> FAIL' in plugin_text:
        entry_notes.append('老车无 OE 多媒体模块(oe resolve FAIL，需用互联驾驶 OnlineServices 入口)')
    if 'show request not taken' in plugin_text:
        entry_notes.append('[!] 出现 show request not taken（高度疑似 NbtAndroidAuto.xml 解析失败或菜单未注册!）')
    res_m = re.findall(r'hw:\s+stream\s+(\d+x\d+)', decoder_text)
    if res_m:
        entry_notes.append('硬解分辨率=%s' % res_m[-1])
    return ctrl_msg, audio_msg, '；'.join(entry_notes)


def _format_four_layer_verdict(st, live_knob_lines=None, record_knob=False,
                               knob_text='', live_knob_text='', audio_text='', carplay_text='',
                               plugin_text='', decoder_text='', detected_most=None, meta=None,
                               raw_trace_text='', fwd_delta=0):
    meta = meta or {}
    out = ['=== 六项跨车全链路自动体检结论 ===']
    # Layer 1
    gw_desc = ('在线 (%s:6801)' % st['gateway_ip']) if st['gateway_ok'] else '未响应/休眠（不影响取日志，仅影响远程重启）'
    out.append('[1] 车机与网关：SSH 连通正常 | ZGW 网关：%s' % gw_desc)
    # Layer 2
    layout = st.get('layout', 'UNKNOWN')
    layout_tag = '上游 A/B 槽位版' if layout == 'UPSTREAM_AB' else ('中文老 NBT 兼容版' if layout == 'ZH_LEGACY' else '未安装/未知结构')
    if not st['installed']:
        l2 = '当前车机尚未安装本插件（仅做原车环境与 MOST 采集，属正常现象）。'
    elif not st['plugin_loaded']:
        l2 = '未生效（%s）！HmiMain3D 未加载插件（常见原因：安装后未重启车机，或未开通 REMOTE_HMI / TERMINAL_UI / CONNECTED_DRIVE 编码）。' % layout_tag
    elif not st['proc_ns']:
        l2 = '异常（%s）！插件已加载但 native_service 后台服务未运行。' % layout_tag
    else:
        missing = []
        if not st['proc_knob']:
            missing.append('nbt_knob(旋钮)')
        if (layout == 'ZH_LEGACY' or meta.get('audio-profile') == 'legacy-b8') and not st['proc_audio']:
            missing.append('audio-owner(B8音源)')
        # In .48, nbt_decoder starts once a phone session connects; absence while waiting_for_phone is normal!
        need_dec = st['proc_cp'] or ('state=running' in (st.get('state_text') or ''))
        if need_dec and not st['proc_dec']:
            missing.append('nbt_decoder(解码器)')
        if missing:
            l2 = '部分异常（%s）！缺失进程：%s' % (layout_tag, '、'.join(missing))
        else:
            l2 = '正常（%s；插件已加载，核心后台服务均在运行）' % layout_tag
    if st.get('slot_ver'):
        l2 += ' | 版本/槽位：%s' % st['slot_ver']
    if st['has_nbtaad']:
        l2 += ' [注意：检测到 NbtAad 插件，可能存在冲突]'
    ctrl_msg, audio_msg, entry_extra = _analyze_control_and_audio(
        st, knob_text, live_knob_text, audio_text, carplay_text, record_knob,
        plugin_text=plugin_text, decoder_text=decoder_text, detected_most=detected_most,
        meta=meta, raw_trace_text=raw_trace_text, fwd_delta=fwd_delta)
    if entry_extra:
        l2 += ' | ' + entry_extra
    out.append('[2] 插件、入口与画面：' + l2)
    # Layer 3
    out.append('[3] 手机与界面：%s（状态：%s）' % (st['phone_verdict'], (st['state_text'] or '无').replace('\n', ' ')))
    # Layer 4 & 5
    out.append('[4] MOST 与旋钮控制 CarPlay：' + ctrl_msg)
    out.append('[5] 声音送达车机与丢帧：' + audio_msg)
    return out


def _safe_run(nbt, cmd, timeout=25):
    try:
        return nbt.run(cmd, check=False, timeout=timeout)
    except Exception as exc:
        return -1, b'', str(exc).encode('utf-8', 'replace')


def _read_delta_fast(nbt, path, before_bytes):
    """Read only newly appended bytes after before_bytes using 4KB dd skip (fast even on huge QNX logs)."""
    block = 4096
    skip_blocks = before_bytes // block
    rem = before_bytes % block
    code, data, _ = _safe_run(nbt, "dd if='%s' bs=%d skip=%d 2>/dev/null" % (path, block, skip_blocks), timeout=20)
    if code == 0 and len(data) > rem:
        return data[rem:]
    return b''


def _file_size(nbt, path):
    code, out, _ = _safe_run(nbt, "ls -ln '%s' 2>/dev/null" % path, timeout=15)
    if code == 0:
        parts = out.decode('ascii', 'replace').strip().split()
        if len(parts) >= 5 and parts[4].isdigit():
            return int(parts[4])
    code, out, _ = _safe_run(nbt, "wc -c < '%s' 2>/dev/null" % path, timeout=15)
    if code == 0:
        tok = out.decode('ascii', 'replace').strip().split()
        if tok and tok[0].isdigit():
            return int(tok[0])
    return 0


def _build_diag_summary(meta, overview_text, probe_text, knob_text, audio_text, carplay_text, live_knob_text, record_knob,
                        preflight=None, plugin_text='', decoder_text='', detected_most=None,
                        user_report=None, raw_trace_text='', fwd_delta=0):
    lines = [
        '=== NBT CarPlay / Android Auto 车机全项诊断体检报告 ===',
        '采集时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'),
        '隐私保护: 已自动跳过联系人/配对文件，并打码 17 位 VIN 与蓝牙 MAC 后半段',
    ]
    if user_report and (user_report.get('car') or user_report.get('issue')):
        lines.append('车主填报车型/年份: %s' % (user_report.get('car') or '(未填)'))
        lines.append('车主反馈问题: %s' % (user_report.get('issue') or '(未填)'))
    if preflight:
        live_cnt = len([ln for ln in live_knob_text.splitlines() if ln.strip()]) if record_knob else None
        lines.append('')
        lines.extend(_format_four_layer_verdict(
            preflight, live_knob_lines=live_cnt, record_knob=record_knob,
            knob_text=knob_text, live_knob_text=live_knob_text, audio_text=audio_text, carplay_text=carplay_text,
            plugin_text=plugin_text, decoder_text=decoder_text, detected_most=detected_most,
            meta=meta, raw_trace_text=raw_trace_text, fwd_delta=fwd_delta))
        lines.append('')
    ver_label = (meta.get('slot-a/version') or meta.get('slot-b/version') or meta.get('VERSION') or '(未安装/缺失)')
    lines += [
        '已安装版本: %s' % ver_label,
        '当前槽位信息 (nbt-aa-slot-info): %s' % ((meta.get('nbt-aa-slot-info') or '(无)').replace('\n', ' | ')),
        '刷入选项快照 (compat-profile): %s' % (meta.get('compat-profile') or '(未记录/旧版)'),
        'MOST 兼容配置 (most-minor): %s' % (meta.get('most-minor') or '(未配置/默认4.4)'),
        '音源配置 (audio-profile): %s' % (meta.get('audio-profile') or '(原版 F3/F6)'),
        '记忆音量档位 (vol-pos): %s' % (meta.get('vol-pos') or '(未保存)'),
        '方向盘配置 (wheel-controls): %s' % (meta.get('wheel-controls') or '(未配置)'),
        '自动切屏 (display-profile): %s' % (meta.get('display-profile') or '(未配置)'),
        '当前运行状态 (nbt-aa-state): %s' % ((meta.get('nbt-aa-state') or '(未知)').replace('\n', ' ')),
        '蓝牙模式 (nbt-cp-bt-mode): %s' % (meta.get('nbt-cp-bt-mode') or '(未知)'),
        '',
        '--- 1. 核心进程与环境检查（旋钮 / 声音 / 画面 / 冲突） ---',
    ]
    has_knob_proc = any('nbt_knob' in ln and 'grep' not in ln for ln in overview_text.splitlines())
    has_ns_proc = any('native_service' in ln and 'grep' not in ln for ln in overview_text.splitlines())
    has_cp_proc = any('nbt_carplay' in ln and 'grep' not in ln for ln in overview_text.splitlines())
    has_dec_proc = any('nbt_decoder' in ln and 'grep' not in ln for ln in overview_text.splitlines())
    has_audio_owner = any('audio-owner' in ln and 'grep' not in ln for ln in overview_text.splitlines())
    has_nbtaad = 'NbtAad' in overview_text or 'NbtAad' in probe_text
    has_hwfail = 'decoder.hwfail' in overview_text
    has_plugin_loaded = 'NbtAndroidAuto.so' in probe_text
    lines.append('HMI 已加载 libNbtAndroidAuto.so: %s' % ('是' if has_plugin_loaded else '否/未检出 (检查编码 REMOTE_HMI 或是否已重启!)'))
    lines.append('native_service 运行中: %s' % ('是' if has_ns_proc else '否 (异常!)'))
    lines.append('nbt_knob 运行中: %s' % ('是' if has_knob_proc else '否 (旋钮/按键失灵关键线索!)'))
    lines.append('audio-owner.sh 运行中: %s' % ('是' if has_audio_owner else '否 (B8 自动音源未跑!)'))
    lines.append('nbt_decoder 运行中: %s' % ('是' if has_dec_proc else '否'))
    lines.append('nbt_carplay 运行中: %s' % ('是' if has_cp_proc else '否 (未插手机或未启动)'))
    lines.append('硬解失败标记 (decoder.hwfail): %s' % ('是 (画面黑屏线索!)' if has_hwfail else '否'))
    lines.append('检测到 NbtAad 插件冲突: %s' % ('是 (可能冲突!)' if has_nbtaad else '否'))
    lines.append('knob.log 大小: %d 字节 | audio-owner.log: %d 字节 | carplay 最新日志: %d 字节'
                 % (len(knob_text.encode('utf-8', 'replace')),
                    len(audio_text.encode('utf-8', 'replace')),
                    len(carplay_text.encode('utf-8', 'replace'))))

    knob_low = knob_text.lower()
    cp_low = carplay_text.lower()
    hints = []
    if not has_plugin_loaded:
        hints.append('[!] HmiMain3D 内存未见 libNbtAndroidAuto.so：请确认已重启车机，且车机已开通 REMOTE_HMI / CONNECTED_DRIVE 编码。')
    if not has_knob_proc:
        hints.append('[!] 进程表里未发现 nbt_knob：请重点看 nbt-aa-boot.log / native.log / system_probe.txt(--probe) 是否缺库或崩溃。')
    if not knob_text.strip():
        hints.append('[!] knob.log 为空或不存在：nbt_knob 未成功启动或无任何总线输出。')
    for kw, msg in [
        ('could not load library', '[!] 发现动态库加载失败 (ldd/so 缺失)。'),
        ('attach', '[?] knob.log 包含 attach 记录：请核对 MOST 版本 (4.2 vs 4.4) 是否握手成功。'),
        ('failed', '[?] knob.log 出现 failed 字样，请查看下方摘录。'),
        ('error', '[?] knob.log 出现 error 字样，请查看下方摘录。'),
        ('timeout', '[?] knob.log 出现 timeout，可能是 MOST/DSI 接口版本不匹配。'),
    ]:
        if kw in knob_low:
            hints.append(msg)
    if 'dropped' in cp_low or 'broken pipe' in cp_low or 'a2i' in cp_low:
        hints.append('[?] carplay 最新日志包含 audio/a2i/dropped/pipe 记录，请查看下方音频与画面摘录。')
    if has_hwfail:
        hints.append('[!] 存在 decoder.hwfail：车机硬件视频解码器报错，请检查分辨率与 carplay/decoder 日志。')
    if record_knob:
        live_lines = [ln for ln in live_knob_text.splitlines() if ln.strip()]
        lines.append('15 秒现场旋钮/按键录制: 已执行，knob.log 新增 %d 行' % len(live_lines))
        if len(live_lines) == 0:
            hints.append('[!] 15 秒现场操作期间 knob.log 新增 0 行：说明 nbt_knob 未收到任何旋钮/按键消息（常见于 MOST 版本不对、实例号不同或未连上总线）。')
        else:
            hints.append('[OK] 15 秒现场操作期间 knob.log 收到 %d 行新记录，请查看 live_knob_test.txt 分析按键码。' % len(live_lines))
    else:
        lines.append('15 秒现场旋钮/按键录制: 未执行（仅静态抓取）')

    lines.append('')
    lines.append('--- 2. 自动初判线索 ---')
    lines.extend(hints or ['未发现明显启动报错，请结合 knob.log / audio-owner.log / system_probe.txt 进一步分析。'])

    if knob_text.strip():
        k_lines = knob_text.splitlines()
        src_lines = [ln for ln in k_lines if '[Source]' in ln or 'MOST' in ln or 'most' in ln or 'attach' in ln.lower()]
        lines.append('')
        lines.append('--- 3. knob.log 开头 40 行（启动与 MOST/DSI 握手） ---')
        lines.extend(k_lines[:40])
        if src_lines:
            lines.append('')
            lines.append('--- 4. knob.log 音源/MOST 关键行（最多 30 行，看真实音源号 B8/F3/F6） ---')
            lines.extend(src_lines[-30:])
        if len(k_lines) > 40:
            lines.append('')
            lines.append('--- 5. knob.log 末尾 30 行 ---')
            lines.extend(k_lines[-30:])

    if audio_text.strip():
        lines.append('')
        lines.append('--- 6. audio-owner.log 末尾 30 行（排查没声音 / B8 音源） ---')
        lines.extend(audio_text.splitlines()[-30:])

    if carplay_text.strip():
        cp_key = [ln for ln in carplay_text.splitlines()
                  if any(k in ln.lower() for k in ('audio', 'a2i', 'input_', 'drop', 'hw', '1280', 'error', 'fail', 'pipe', 'usb', 'keyframe'))]
        if cp_key:
            lines.append('')
            lines.append('--- 7. 最新 carplay 日志音频/画面/USB 关键行（最多 40 行） ---')
            lines.extend(cp_key[-40:])

    if record_knob and live_knob_text.strip():
        lines.append('')
        lines.append('--- 8. 15 秒现场录制 knob.log 新增内容（最多 60 行） ---')
        lines.extend(live_knob_text.splitlines()[:60])

    if raw_trace_text.strip():
        lines.append('')
        lines.append('--- 9. RAM 临时只读 MOST 原始报文摘录（最多 60 行） ---')
        lines.extend(raw_trace_text.splitlines()[:60])

    return '\n'.join(lines) + '\n'


def save_logs(nbt, log, target_zip, root='', record_knob=False, record_seconds=15,
              host=DEFAULT_HOST, gateway='', ask_no_iphone=None, user_report=None):
    ram_rt = '/fs/ram3/nbt-aa-native'
    knob_log_path = ram_rt + '/knob.log'
    live_knob_bytes = b''
    live_native_bytes = b''
    raw_trace_text = ''
    detected_most = None
    before_fwd = None
    after_fwd = None

    preflight = None
    if not root:
        while True:
            log('正在执行四层前置体检（车机/网关 → 插件/服务 → 手机USB/界面状态）...')
            preflight = _preflight_diag_probe(nbt, host, gateway=gateway, root=root)
            if preflight['usb_apple'] or preflight['proc_cp'] or ask_no_iphone is None:
                break
            log('  [提示] 当前车机未检测到 iPhone（USB 未识别且 CarPlay 未运行）。')
            choice = ask_no_iphone(record_knob) if ask_no_iphone.__code__.co_argcount >= 1 else ask_no_iphone()
            if choice is None:
                log('已取消保存诊断日志。')
                return False
            if choice is True or choice == 'retry':
                log('正在重新检测手机连接状态...')
                continue
            if choice == 'skip_rec':
                record_knob = False
                log('按用户选择：跳过 15 秒现场录制，直接静态导出当前全量车机日志。')
            elif choice == 'record_anyway':
                record_knob = True
                log('按用户选择：继续导出并录制 15 秒原车 MOST 旋钮/音量报文（报告将标注未插手机）。')
            else:
                log('按用户选择：继续导出当前状态日志（报告将标注 USB 未识别到 iPhone）。')
            break

        for line in _format_four_layer_verdict(preflight, record_knob=False)[:4]:
            log('  ' + line)

    # Check if running nbt_knob is healthy BEFORE 15s recording; if absent or link down, use RAM-only fallback!
    knob_healthy = False
    if not root and preflight and preflight['proc_knob']:
        _, ktail_chk, _ = _safe_run(nbt, "tail -120 '%s' 2>/dev/null" % knob_log_path, timeout=15)
        ktail_str = ktail_chk.decode('utf-8', 'replace')
        knob_healthy = ('[MOST] link up' in ktail_str or 'link=up' in ktail_str) and not (
            'link=detached' in ktail_str or 'link=down' in ktail_str)
        fwd_m = re.findall(r'forwarded=(\d+)', ktail_str)
        if fwd_m:
            before_fwd = int(fwd_m[-1])

    if record_knob and not root:
        if knob_healthy:
            log('准备开始 %d 秒现场旋钮/按键录制（100%% 只读，不会修改车机）...' % record_seconds)
            before_knob = _file_size(nbt, knob_log_path)
            before_native = _file_size(nbt, ram_rt + '/native.log')
            log('>>> 请在接下来 %d 秒内依次操作：' % record_seconds)
            log('    1. 顺时针/逆时针转动 iDrive 旋钮几下、上下左右拨动并按下确认；')
            log('    2. 按一下 BACK 或 MENU 键；')
            log('    3. 拧一下中控音量旋钮、按一下方向盘切歌/滚轮。')
            for remain in range(record_seconds, 0, -3):
                log('    录制中，剩余约 %d 秒...' % remain)
                time.sleep(min(3, remain))
            log('现场录制结束，正在抓取全量诊断日志与车机环境信息...')
            live_knob_bytes = _read_delta_fast(nbt, knob_log_path, before_knob)
            live_native_bytes = _read_delta_fast(nbt, ram_rt + '/native.log', before_native)
            fwd_after = re.findall(r'forwarded=(\d+)', live_knob_bytes.decode('utf-8', 'replace'))
            if not fwd_after:
                _, ktail2, _ = _safe_run(nbt, "tail -30 '%s' 2>/dev/null" % knob_log_path, timeout=10)
                fwd_after = re.findall(r'forwarded=(\d+)', ktail2.decode('utf-8', 'replace'))
            if fwd_after:
                after_fwd = int(fwd_after[-1])
        else:
            log('检测到车机当前未运行正常的 nbt_knob（可能尚未安装或 MOST 版本不匹配），启用 RAM 临时只读兜底录制（零写入硬盘）...')
            def _fallback_probe_and_record(ram_knob):
                nonlocal detected_most, raw_trace_text
                detected_most = detect_most_minor(nbt, log, ram_knob)
                minor = detected_most or '4'
                log('>>> 已自动切换到 MOST 4.%s，准备进行 %d 秒原始报文只读录制，请依次转动旋钮/拨动/按音量/方向盘滚轮...'
                    % (minor, record_seconds))
                cmd = (
                    "rm -f /fs/ram3/nbt-diag-raw.fifo; "
                    "NBT_VOL_OFF=1 NBT_MOST_MINOR=%s LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib "
                    "'%s' --trace --seconds %d --fifo /fs/ram3/nbt-diag-raw.fifo 2>&1; "
                    "rm -f /fs/ram3/nbt-diag-raw.fifo" % (minor, ram_knob, record_seconds)
                )
                _, raw_out, _ = _safe_run(nbt, cmd, timeout=record_seconds + 15)
                raw_trace_text = raw_out.decode('utf-8', 'replace')
            _with_temp_ram_knob(nbt, log, _fallback_probe_and_record)

    # Order matters: live RAM logs FIRST so live carplay-1.log & nbt_decoder-1.log always take precedence over disk snapshots!
    sources = []
    code, ram_out, _ = _safe_run(nbt, "ls -t '%s' 2>/dev/null" % ram_rt, timeout=15)
    if code == 0:
        for name in ram_out.decode('utf-8', 'replace').split():
            if name in PRIVACY_EXCLUDED_NAMES:
                continue
            if name != 'knob.log' and (name.endswith('.log') or name.endswith('.txt')):
                full = ram_rt + '/' + name
                if full not in sources:
                    sources.append(full)

    fixed_sources = [
        '/fs/ram3/nbt-aa-plugin.log',
        '/fs/ram3/nbt-aa-boot.log',
        '/fs/ram3/nbt-aa-state',
        SLOT_INFO,
        '/fs/ram3/nbt-aa-source',
        '/fs/ram3/nbt-aa-auxsource',
        '/fs/ram3/nbt-aa-keyposition',
        '/fs/ram3/nbt-aa-pdc',
        '/fs/ram3/nbt-aa-gear',
        '/fs/ram3/nbt-aa-hmidisplay',
        '/fs/ram3/nbt-aa-gain',
        '/fs/ram3/nbt-reboot.log',
        '/fs/ram3/nbt-cluster.log',
        '/fs/ram3/nbt-cp-bt-mode',
        ram_rt + '/native.log',
        ram_rt + '/audio-owner.log',
        ram_rt + '/display-owner.log',
        root + RT_DIR + '/VERSION',
        root + RT_DIR + '/slot',
        root + RT_DIR + '/slot-a/version',
        root + RT_DIR + '/slot-b/version',
        root + RT_DIR + '/compat-profile',
        root + RT_DIR + '/most-minor',
        root + RT_DIR + '/audio-profile',
        root + RT_DIR + '/audio-source',
        root + RT_DIR + '/vol-pos',
        root + RT_DIR + '/audio-gain',
        root + RT_DIR + '/wheel-controls',
        root + RT_DIR + '/display-profile',
        root + RT_DIR + '/gateway',
        root + RT_DIR + '/vid.dpi',
        root + RT_DIR + '/disabled',
        root + RT_DIR + '/cluster-off',
        root + RT_DIR + '/trip.off',
        root + RT_DIR + '/decoder.novolume',
    ]
    for path in fixed_sources:
        if path not in sources:
            sources.append(path)

    for directory in (root + RT_DIR + '/logs', root + RT_DIR + '/logs.prev', root + RT_DIR + '/snapshots'):
        for name in _listing(nbt, directory):
            if name in PRIVACY_EXCLUDED_NAMES:
                continue
            full = directory + '/' + name
            if full not in sources:
                sources.append(full)

    count = 0
    meta = {}
    knob_text = ''
    audio_text = ''
    carplay_text = ''
    carplay_from_ram = False
    plugin_text = ''
    decoder_text = ''
    decoder_from_ram = False
    flag_zero_ok = ('cluster-off', 'trip.off', 'disabled', 'decoder.novolume')

    with zipfile.ZipFile(target_zip, 'w', zipfile.ZIP_DEFLATED) as archive:
        if user_report and (user_report.get('car') or user_report.get('issue')):
            rep = (
                '采集时间: %s\n'
                '车型与年份: %s\n'
                '遇到的问题: %s\n'
                % (time.strftime('%Y-%m-%d %H:%M:%S'),
                   user_report.get('car') or '(未填)',
                   user_report.get('issue') or '(未填)')
            )
            archive.writestr('USER_REPORT.txt', rep.encode('utf-8'))
            count += 1

        for path in sources:
            base = path.rsplit('/', 1)[-1]
            if base in PRIVACY_EXCLUDED_NAMES:
                continue
            code, data, _ = _safe_run(nbt, "cat '%s' 2>/dev/null" % path, timeout=20)
            if code == 0 and (data or path.endswith(flag_zero_ok)):
                arcname = path.lstrip('/')
                clean_data = sanitize_log_bytes(arcname, data)
                archive.writestr(arcname, clean_data)
                count += 1
                text_val = clean_data.decode('utf-8', 'replace')
                if base in ('VERSION', 'most-minor', 'audio-profile', 'wheel-controls', 'display-profile',
                            'nbt-aa-state', 'nbt-cp-bt-mode', 'nbt-aa-slot-info', 'compat-profile',
                            'vol-pos', 'nbt-aa-source'):
                    meta[base] = text_val.strip()
                elif path.endswith('/slot-a/version'):
                    meta['slot-a/version'] = text_val.strip()
                elif path.endswith('/slot-b/version'):
                    meta['slot-b/version'] = text_val.strip()

                is_ram = path.startswith(ram_rt + '/')
                if path == knob_log_path:
                    knob_text = text_val
                elif path == '/fs/ram3/nbt-aa-plugin.log':
                    plugin_text = text_val
                elif path == ram_rt + '/audio-owner.log':
                    audio_text = text_val
                elif base.startswith('carplay-') and base.endswith('.log'):
                    if (is_ram and not carplay_from_ram) or (not carplay_text):
                        carplay_text = text_val
                        if is_ram:
                            carplay_from_ram = True
                elif base.startswith('nbt_decoder') and base.endswith('.log'):
                    if (is_ram and not decoder_from_ram) or (not decoder_text):
                        decoder_text = text_val
                        if is_ram:
                            decoder_from_ram = True

        # Save knob.log head (startup MOST/DSI handshake) + tail (fast, never aborts zip on timeout)
        _, knob_head_data, _ = _safe_run(nbt, "sed 200q '%s' 2>/dev/null" % knob_log_path, timeout=20)
        if knob_head_data:
            knob_head_data = sanitize_log_bytes('knob-head.log', knob_head_data)
            archive.writestr('knob-head.log', knob_head_data)
            count += 1
        knob_sz = _file_size(nbt, knob_log_path)
        if knob_sz > 262144:
            knob_tail_data = _read_delta_fast(nbt, knob_log_path, knob_sz - 262144)
        else:
            _, knob_tail_data, _ = _safe_run(nbt, "tail -1500 '%s' 2>/dev/null" % knob_log_path, timeout=25)
        if knob_tail_data:
            knob_tail_data = sanitize_log_bytes(knob_log_path.lstrip('/'), knob_tail_data)
            archive.writestr(knob_log_path.lstrip('/'), knob_tail_data)
            count += 1
        if not knob_text:
            knob_text = (knob_head_data.decode('utf-8', 'replace') + '\n' + knob_tail_data.decode('utf-8', 'replace')).strip()

        # If MOST link failed or nbt_knob wasn't running at all (and not already probed above), passively probe 4.4 vs 4.2 in RAM!
        if not root and detected_most is None and (
                not (preflight and preflight['proc_knob'])
                or (('link=detached' in knob_text or 'link=down' in knob_text or not knob_text.strip()) and '[MOST] link up' not in knob_text)):
            log('检测到当前 MOST 总线未连通或插件未运行，正在 RAM 临时只读探测本车支持的 MOST 版本（4.4 / 4.2）...')
            detected_most = _with_temp_ram_knob(nbt, log, lambda kb: detect_most_minor(nbt, log, kb))

        overview_cmd = (
            "echo '=== uname ==='; uname -a; "
            "echo '=== Active slot symlink ==='; ls -l '%s' 2>/dev/null; "
            "echo '=== RT_DIR ==='; ls -la '%s' 2>/dev/null; "
            "echo '=== Upstream Slots (if any) ==='; ls -la '%s/slot-a' '%s/slot-b' 2>/dev/null; "
            "echo '=== PLUGIN_DIR ==='; ls -la '%s' 2>/dev/null; "
            "echo '=== All Plugins ==='; ls -la '%s/var/opt/hmi/data/rw/Plugins' /opt/hmi/ID5/data/ro/Plugins 2>/dev/null; "
            "echo '=== RAM dir (incl. decoder flags) ==='; ls -la '%s' 2>/dev/null; "
            "echo '=== pidin arg (core + audio + MOST/DSI) ==='; pidin arg 2>&1 | grep -e native_service -e nbt_ -e NmeCmdLine -e audio-owner -e display-owner -e HmiMain -e most -e MOST -e dsi -e DSI -e zbe -e ZBE -e a2i -e io-audio -e natp -e Audio | grep -v grep"
            % (SLOT_LINK, root + RT_DIR, root + RT_DIR, root + RT_DIR, root + PLUGIN_DIR, root, ram_rt)
        )
        _, overview_data, _ = _safe_run(nbt, overview_cmd, timeout=25)
        overview_clean = sanitize_log_bytes('overview.txt', overview_data or b'(overview timeout)\n')
        archive.writestr('overview.txt', overview_clean)
        count += 1

        probe_cmd = (
            "echo '=== NBT Hardware / Firmware Versions ==='; "
            "cat /etc/version /etc/version.txt /opt/hmi/ID5/data/ro/version* 2>/dev/null | sed 40q; "
            "ls -la /fs/sda0/info/manifest_*.xml 2>/dev/null; "
            "grep -e 'NBT' -e 'version' -e 'Version' -e 'SW' /fs/sda0/info/manifest_*.xml 2>/dev/null | sed 40q; "
            "echo '=== Screen / Display Geometry Hints ==='; "
            "sloginfo 2>/dev/null | grep -e DisplayManagerScreen -e '1280x480' -e '800x480' | tail -20; "
            "echo '=== HmiMain3D loaded plugins ==='; "
            "pidin -p HmiMain3D mem 2>/dev/null | grep -e NbtAndroidAuto -e NbtAad -e NbtCarPlay -e NbtSport; "
            "echo '=== DSI & MOST Libraries ==='; "
            "ls -la /opt/sys/lib/libsys_dsi* /opt/sys/lib/libmost* /usr/lib/libdsi* /lib/libmost* 2>/dev/null; "
            "echo '=== nbt_knob --probe (read-only DSI symbol check) ==='; "
            "if test -x '%s/nbt_knob'; then LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib '%s/nbt_knob' --probe 2>&1; "
            "elif test -x '%s/slot-a/nbt_knob'; then LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib '%s/slot-a/nbt_knob' --probe 2>&1; "
            "elif test -x '%s/nbt_knob'; then LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib '%s/nbt_knob' --probe 2>&1; else echo 'nbt_knob missing'; fi; "
            "echo '=== Audio / Amp devices (/dev/a2i /dev/snd /etc/a2i*) ==='; "
            "ls -la /dev/a2i* /dev/snd* /dev/audio* /etc/a2i* 2>/dev/null; "
            "pidin -p AudioProcess arg 2>/dev/null; "
            "echo '=== USB devices (Apple / iPhone / CarPlay) ==='; "
            "usb -v 2>/dev/null | grep -e 'Device Address' -e 'Vendor' -e 'Product' -e 'Class' -e 'Apple' -e 'iPhone' | sed 60q; "
            "echo '=== /dev/shmem (nbt/most/dsi) ==='; "
            "ls -la /dev/shmem 2>/dev/null | grep -e nbt -e most -e dsi -e cp -e aa; "
            "echo '=== Active XML applicationType & slot link ==='; "
            "ls -l '%s' 2>/dev/null; "
            "grep -e 'applicationType' '%s/NbtAndroidAuto.xml' '%s/slot-a/NbtAndroidAuto.xml' '%s/slot-b/NbtAndroidAuto.xml' 2>/dev/null; "
            "echo '=== nbt_knob binary checksums ==='; "
            "cksum '%s/nbt_knob' '%s/slot-a/nbt_knob' '%s/slot-b/nbt_knob' '%s/nbt_knob' 2>/dev/null"
            % (ram_rt, ram_rt, root + RT_DIR, root + RT_DIR, root + RT_DIR, root + RT_DIR,
               SLOT_LINK, root + PLUGIN_DIR, root + RT_DIR, root + RT_DIR,
               ram_rt, root + RT_DIR, root + RT_DIR, root + RT_DIR)
        )
        _, probe_data, _ = _safe_run(nbt, probe_cmd, timeout=25)
        probe_clean = sanitize_log_bytes('system_probe.txt', probe_data or b'(system_probe timeout)\n')
        archive.writestr('system_probe.txt', probe_clean)
        count += 1

        # Save full unfiltered sloginfo tail (3000 lines, sanitized)
        _, slog_full_data, _ = _safe_run(nbt, "sloginfo 2>/dev/null | tail -3000", timeout=25)
        if slog_full_data:
            archive.writestr('slog.txt', sanitize_log_bytes('slog.txt', slog_full_data))
            count += 1

        live_knob_text = sanitize_log_bytes('live_knob_test.txt', live_knob_bytes).decode('utf-8', 'replace')
        live_native_text = sanitize_log_bytes('live_knob_test.txt', live_native_bytes).decode('utf-8', 'replace')
        if record_knob and (live_knob_bytes or live_native_bytes or knob_healthy):
            live_report = (
                '=== %d 秒现场旋钮/按键录制：knob.log 新增 (%d 字节) ===\n%s\n'
                '=== %d 秒现场录制：native.log 新增 (%d 字节) ===\n%s\n'
                % (record_seconds, len(live_knob_bytes), live_knob_text or '(无新增记录)',
                   record_seconds, len(live_native_bytes), live_native_text or '(无新增记录)')
            )
            archive.writestr('live_knob_test.txt', live_report.encode('utf-8'))
            count += 1

        raw_trace_clean = sanitize_log_bytes('live_most_raw_trace.txt', raw_trace_text.encode('utf-8')).decode('utf-8', 'replace') if raw_trace_text else ''
        if raw_trace_clean:
            archive.writestr('live_most_raw_trace.txt', raw_trace_clean.encode('utf-8'))
            count += 1

        fwd_delta = (after_fwd - before_fwd) if (before_fwd is not None and after_fwd is not None and after_fwd >= before_fwd) else 0
        summary_text = _build_diag_summary(
            meta,
            overview_clean.decode('utf-8', 'replace'),
            probe_clean.decode('utf-8', 'replace'),
            knob_text,
            audio_text,
            carplay_text,
            live_knob_text,
            record_knob,
            preflight=preflight,
            plugin_text=plugin_text,
            decoder_text=decoder_text,
            detected_most=detected_most,
            user_report=user_report,
            raw_trace_text=raw_trace_clean,
            fwd_delta=fwd_delta,
        )
        archive.writestr('SUMMARY.txt', sanitize_log_bytes('SUMMARY.txt', summary_text.encode('utf-8')))
        count += 1

    if preflight:
        live_cnt = len([ln for ln in live_knob_text.splitlines() if ln.strip()]) if record_knob else None
        log('')
        for line in _format_four_layer_verdict(
                preflight, live_knob_lines=live_cnt, record_knob=record_knob,
                knob_text=knob_text, live_knob_text=live_knob_text, audio_text=audio_text, carplay_text=carplay_text,
                plugin_text=plugin_text, decoder_text=decoder_text, detected_most=detected_most,
                meta=meta, raw_trace_text=raw_trace_clean, fwd_delta=fwd_delta):
            log(line)
    log('已保存 %d 个脱敏诊断文件（含中文体检报告 SUMMARY.txt）：%s' % (count, target_zip))
    log('请将此 ZIP 文件直接发送给开发者（发微信群 / 私信 / GitHub Issue 均可，已自动隐藏 VIN 与蓝牙地址后段）。')
    return True


def reboot(nbt, log):
    """Reboot the head unit as the page's "Restart system" does: nbt_reset (UDS 11 01 through the car's gateway, the
    address from the package's gateway file). QNX's "shutdown -S reboot" crashed the HMI instead (car 2026-11-30).
    The SSH connection ends with the reboot, so a closed channel counts as done; an exit code as failure (127 no
    nbt_reset, 1 gateway not reachable, 2 reset refused, 3 no answer)."""
    log(tr('rebooting'))
    transport = nbt.client.get_transport()
    channel = transport.open_session(timeout=20)
    channel.exec_command("R='%s'; test -x $R/nbt_reset || exit 127; LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib "
                         "$R/nbt_reset `cat $R/gateway 2>/dev/null`" % RT_DIR)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if channel.exit_status_ready():
            code = channel.recv_exit_status()
            if code != 0:
                err = channel.recv_stderr(65536) if channel.recv_stderr_ready() else b''
                out = channel.recv(65536) if channel.recv_ready() else b''
                raise InstallError('车机重启失败（%d）：%s' % (code, (out + err).decode('utf-8', 'replace')))
            break
        if channel.closed or not transport.is_active():
            break
        time.sleep(0.1)
    log(tr('rebooted'))


def reboot_via_hsfz(gateway, log, timeout=5.0):
    """Send BMW HSFZ UDS ECUReset (0x11 0x01 Hard Reset) to HU_NBT (0x63) directly via ZGW gateway:6801.
    Works without SSH and even after uninstalling the plugin (never uses QNX /sbin/shutdown)."""
    log('正在连接车辆网关 %s:6801 发送 HU_NBT 硬重启指令…' % gateway)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((gateway, 6801))
        # HSFZ frame: length=4 (u32 BE), control=0x0001 (u16 BE), src=0xF4 (tester), dst=0x63 (HU_NBT), UDS 11 01
        sock.sendall(struct.pack('>IHBBBB', 4, 0x0001, 0xF4, 0x63, 0x11, 0x01))
        deadline = time.monotonic() + timeout
        buf = b''
        got_ack = False
        while time.monotonic() < deadline:
            sock.settimeout(max(0.2, deadline - time.monotonic()))
            try:
                chunk = sock.recv(1024)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            while len(buf) >= 6:
                plen, ctrl = struct.unpack('>IH', buf[:6])
                if len(buf) < 6 + plen:
                    break
                payload = buf[6:6 + plen]
                buf = buf[6 + plen:]
                if ctrl == 0x0002:
                    got_ack = True
                elif ctrl == 0x0001 and len(payload) >= 4 and payload[0] == 0x63 and payload[1] == 0xF4:
                    uds = payload[2:]
                    if len(uds) >= 1 and uds[0] == 0x51:
                        log('HU_NBT 已接受硬重启（0x51），主机正在重启，约 30–40 秒恢复。')
                        return
                    if len(uds) >= 3 and uds[0] == 0x7F and uds[1] == 0x11:
                        raise InstallError('HU_NBT 拒绝重启（NRC 0x%02X），请确认车辆已挂 P 档静止。' % uds[2])
        if got_ack:
            log('网关已转发硬重启指令，NBT 主机正在重启（约 30–40 秒恢复）。')
            return
        raise InstallError('未收到 HU_NBT 重启响应，请检查点火开关是否打开、ENET 网线是否连接。')
    except InstallError:
        raise
    except OSError as exc:
        raise InstallError('连接车辆网关 %s:6801 失败：%s' % (gateway, exc))
    finally:
        sock.close()


def checked_gateway(text):
    """The gateway field as an IPv4 address, '' if empty; InstallError if it is something else (it goes into a file
    the head unit's page passes to a program)."""
    text = text.strip()
    if not text:
        return ''
    try:
        return str(ipaddress.IPv4Address(text))
    except ValueError:
        raise InstallError(tr('gateway_bad') % text)


# --------------------------------------------------------------------------------------------------------------------
def run_cli(args):
    if paramiko is None:
        sys.exit(tr('no_paramiko'))
    password = None if args.key else getpass.getpass('%s %s@%s: ' % (tr('password'), args.user, args.host))
    nbt = Nbt(args.host, args.port, args.user, password=password, key_file=args.key)
    try:
        if args.cli == 'logs':
            save_logs(nbt, print, args.output or 'nbt-aa-logs-%s.zip' % time.strftime('%Y%m%d-%H%M%S'),
                      args.root, record_knob=getattr(args, 'record_knob', False))
        elif args.cli == 'install':
            install(nbt, print, args.root, force=args.force, gateway=checked_gateway(args.gateway))
        elif args.cli == 'reboot':
            reboot(nbt, print)
        else:
            uninstall(nbt, print, args.root)
    finally:
        nbt.close()


def run_gui(args):
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title(APP_NAME)
    root.minsize(780, 720)
    frame = ttk.Frame(root, padding=10)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=tr('intro'), wraplength=740).grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 6))
    fields = {}
    for row, (key, default, show) in enumerate([('host', args.host, ''), ('port', str(args.port), ''),
                                                 ('user', args.user, ''), ('password', default_password(), '*')], start=1):
        ttk.Label(frame, text=tr(key)).grid(row=row, column=0, sticky='w', pady=2)
        var = tk.StringVar(value=default)
        ttk.Entry(frame, textvariable=var, show=show, width=32).grid(row=row, column=1, sticky='w', pady=2)
        fields[key] = var
    # the car's gateway for the page's "Restart system": empty = the installer searches while installing
    ttk.Label(frame, text=tr('gateway')).grid(row=5, column=0, sticky='w', pady=2)
    fields['gateway'] = tk.StringVar(value=args.gateway)
    ttk.Entry(frame, textvariable=fields['gateway'], width=32).grid(row=5, column=1, sticky='w', pady=2)

    profiles = available_profiles()
    profile_map = {label: pname for pname, label in profiles}
    ttk.Label(frame, text='选择刷入版本').grid(row=6, column=0, sticky='w', pady=2)
    fields['profile'] = tk.StringVar(value=profiles[0][1] if profiles else '')
    profile_combo = ttk.Combobox(frame, textvariable=fields['profile'],
                                 values=[label for _, label in profiles], state='readonly', width=50)
    profile_combo.grid(row=6, column=1, columnspan=3, sticky='w', pady=2)

    preset_choices = [
        ('new_nbt', '新款/通用 NBT（默认原版：自动 MOST + F3/F6 + 完整菜单，不打老车补丁）'),
        ('old_001', '早期老 NBT（如 001：MOST 4.2 + B8 + 音量记忆 + 滚轮切歌 + 提速 + 精简菜单）'),
        ('custom', '自定义（在下方按车型自由选择）'),
    ]
    preset_map = {label: code for code, label in preset_choices}
    preset_label_by_code = {code: label for code, label in preset_choices}
    ttk.Label(frame, text='车机适配预设').grid(row=7, column=0, sticky='w', pady=2)
    fields['preset'] = tk.StringVar(value=preset_choices[0][1])
    preset_combo = ttk.Combobox(frame, textvariable=fields['preset'],
                                values=[label for _, label in preset_choices], state='readonly', width=50)
    preset_combo.grid(row=7, column=1, columnspan=3, sticky='w', pady=2)

    most_choices = [
        ('auto', '自动探测（推荐，兼容 MOST 4.2 与 4.4）'),
        ('2', 'MOST 4.2（早期 001 老 NBT）'),
        ('4', 'MOST 4.4（新款 NBT）'),
    ]
    most_map = {label: code for code, label in most_choices}
    most_label_by_code = {code: label for code, label in most_choices}
    ttk.Label(frame, text='MOST 控制接口').grid(row=8, column=0, sticky='w', pady=2)
    fields['most'] = tk.StringVar(value=most_choices[0][1])
    most_combo = ttk.Combobox(frame, textvariable=fields['most'],
                              values=[label for _, label in most_choices], state='readonly', width=50)
    most_combo.grid(row=8, column=1, columnspan=3, sticky='w', pady=2)

    audio_choices = [
        ('upstream', '原版 F3 / F6（新款 NBT 选；早期 001 老车不支持）'),
        ('legacy-b8', '老车 B8 通道（早期 001 老 NBT 专用，不支持 F3/F6 时选）'),
    ]
    audio_map = {label: code for code, label in audio_choices}
    audio_label_by_code = {code: label for code, label in audio_choices}
    ttk.Label(frame, text='音源通道方案').grid(row=9, column=0, sticky='w', pady=2)
    fields['audio'] = tk.StringVar(value=audio_choices[0][1])
    audio_combo = ttk.Combobox(frame, textvariable=fields['audio'],
                               values=[label for _, label in audio_choices], state='readonly', width=50)
    audio_combo.grid(row=9, column=1, columnspan=3, sticky='w', pady=2)

    opt_frame = ttk.LabelFrame(frame, text='早期老 NBT 专属修复与提速选项（仅 .48 版可选；新款 NBT 通常无需勾选）', padding=(8, 4))
    opt_frame.grid(row=10, column=0, columnspan=4, sticky='ew', pady=(6, 4))
    opt_vol3 = tk.BooleanVar(value=False)
    opt_wheel1 = tk.BooleanVar(value=False)
    opt_usbfast = tk.BooleanVar(value=False)
    opt_display1 = tk.BooleanVar(value=False)
    chk_vol3 = ttk.Checkbutton(opt_frame, text='老车 30 档动态音量静音与记忆（旋钮 + 方向盘 Vol±，需 B8）', variable=opt_vol3)
    chk_wheel1 = ttk.Checkbutton(opt_frame, text='老车方向盘小滚轮与中控左右切歌（左=上一首 / 右=下一首）', variable=opt_wheel1)
    chk_usbfast = ttk.Checkbutton(opt_frame, text='纯 USB 连接提速（砍掉 4 处死等，连接快约 6 秒）', variable=opt_usbfast)
    chk_display1 = ttk.Checkbutton(opt_frame, text='插拔手机自动进退屏（插线自动进 CarPlay / 拔线回原车菜单）', variable=opt_display1)
    chk_vol3.grid(row=0, column=0, sticky='w', padx=(0, 12), pady=1)
    chk_wheel1.grid(row=1, column=0, sticky='w', padx=(0, 12), pady=1)
    chk_usbfast.grid(row=0, column=1, sticky='w', pady=1)
    chk_display1.grid(row=1, column=1, sticky='w', pady=1)

    menu_frame = ttk.LabelFrame(
        frame,
        text='车机设置菜单可选项（不勾选 = 不刷入、不在车机设置中显示；老车 001 预设已自动取消无用项）',
        padding=(8, 4),
    )
    menu_frame.grid(row=11, column=0, columnspan=4, sticky='ew', pady=(2, 4))
    menu_vars = {}
    menu_checks = []
    for idx, (mkey, _wids, _short, mlabel, _offs, _rms) in enumerate(MENU_ITEM_SPECS):
        mvar = tk.BooleanVar(value=True)
        mchk = ttk.Checkbutton(menu_frame, text=mlabel, variable=mvar)
        mchk.grid(row=idx // 2, column=idx % 2, sticky='w', padx=(0, 12 if (idx % 2 == 0) else 0), pady=1)
        menu_vars[mkey] = mvar
        menu_checks.append(mchk)

    upstream_only_widgets = [preset_combo, audio_combo, chk_vol3, chk_wheel1, chk_usbfast, chk_display1] + menu_checks
    _syncing = {'busy': False}

    def sync_option_states():
        is_up = profile_map.get(fields['profile'].get()) == 'payload_upstream'
        for w in upstream_only_widgets:
            if is_up:
                w.configure(state='readonly' if isinstance(w, ttk.Combobox) else 'normal')
            else:
                w.configure(state='disabled')

    def on_preset_changed(_evt=None):
        if _syncing['busy']:
            return
        code = preset_map.get(fields['preset'].get(), 'custom')
        if code == 'custom':
            return
        _syncing['busy'] = True
        try:
            if code == 'new_nbt':
                fields['most'].set(most_label_by_code['auto'])
                fields['audio'].set(audio_label_by_code['upstream'])
                opt_vol3.set(False)
                opt_wheel1.set(False)
                opt_usbfast.set(False)
                opt_display1.set(False)
                for mv in menu_vars.values():
                    mv.set(True)
            elif code == 'old_001':
                fields['most'].set(most_label_by_code['2'])
                fields['audio'].set(audio_label_by_code['legacy-b8'])
                opt_vol3.set(True)
                opt_wheel1.set(True)
                opt_usbfast.set(True)
                opt_display1.set(True)
                for mv in menu_vars.values():
                    mv.set(False)
        finally:
            _syncing['busy'] = False

    def on_manual_opt_changed(*_args):
        if _syncing['busy']:
            return
        _syncing['busy'] = True
        try:
            if opt_vol3.get() and audio_map.get(fields['audio'].get()) != 'legacy-b8':
                fields['audio'].set(audio_label_by_code['legacy-b8'])
            if audio_map.get(fields['audio'].get()) != 'legacy-b8' and opt_vol3.get():
                opt_vol3.set(False)
            fields['preset'].set(preset_label_by_code['custom'])
        finally:
            _syncing['busy'] = False

    def on_audio_changed(_evt=None):
        if _syncing['busy']:
            return
        _syncing['busy'] = True
        try:
            if audio_map.get(fields['audio'].get()) != 'legacy-b8':
                opt_vol3.set(False)
            fields['preset'].set(preset_label_by_code['custom'])
        finally:
            _syncing['busy'] = False

    profile_combo.bind('<<ComboboxSelected>>', lambda _e: sync_option_states())
    preset_combo.bind('<<ComboboxSelected>>', on_preset_changed)
    most_combo.bind('<<ComboboxSelected>>', on_manual_opt_changed)
    audio_combo.bind('<<ComboboxSelected>>', on_audio_changed)
    for var in (opt_vol3, opt_wheel1, opt_usbfast, opt_display1) + tuple(menu_vars.values()):
        var.trace_add('write', on_manual_opt_changed)

    buttons = ttk.Frame(frame)
    buttons.grid(row=12, column=0, columnspan=4, sticky='w', pady=6)
    output = scrolledtext.ScrolledText(frame, height=11, state='disabled', font=('Courier', 9))
    output.grid(row=13, column=0, columnspan=4, sticky='nsew')
    frame.rowconfigure(13, weight=1)
    frame.columnconfigure(3, weight=1)
    messages = queue.Queue()
    widgets = [profile_combo, preset_combo, most_combo, audio_combo, chk_vol3, chk_wheel1, chk_usbfast, chk_display1] + menu_checks
    sync_option_states()

    def log(text):
        messages.put(str(text))

    def _reveal_in_explorer(path):
        try:
            if sys.platform == 'win32' and os.path.exists(path):
                subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
        except Exception:
            pass

    def pump():
        while not messages.empty():
            item = messages.get()
            if item == '\0done':
                for widget in widgets:
                    widget.configure(state='readonly' if isinstance(widget, ttk.Combobox) else 'normal')
                sync_option_states()
                continue
            if isinstance(item, str) and item.startswith('\0gateway '):
                fields['gateway'].set(item.split(' ', 1)[1])
                continue
            if isinstance(item, tuple) and item[0] == '\0probe_result':
                res = item[1]
                msg = (
                    '%s\n\n%s\n\n'
                    '实车只读检测摘要：\n%s\n\n'
                    '是否按此推荐自动切换上方「车机适配预设」？（仅修改勾选，不会立即刷入）'
                    % (res['title'], res['reason'], '\n'.join(res['details']))
                )
                if messagebox.askyesno(APP_NAME, msg):
                    if profile_map.get(fields['profile'].get()) != 'payload_upstream' and profiles:
                        for pname, plabel in profiles:
                            if pname == 'payload_upstream':
                                fields['profile'].set(plabel)
                                break
                        sync_option_states()
                    fields['preset'].set(preset_label_by_code.get(res['recommended_preset'], preset_choices[0][1]))
                    on_preset_changed()
                continue
            if isinstance(item, tuple) and item[0] == '\0logs_saved':
                saved_path = item[1]
                _reveal_in_explorer(saved_path)
                messagebox.showinfo(
                    APP_NAME,
                    '脱敏诊断日志已保存并自动打开所在文件夹：\n%s\n\n'
                    '直接把这个 ZIP 文件发到微信群 / 私信 / GitHub Issue 即可\n'
                    '（已自动隐藏 VIN 与蓝牙地址后段，不含通讯录与最近通话）。' % saved_path
                )
                continue
            output.configure(state='normal')
            output.insert('end', item + '\n')
            output.see('end')
            output.configure(state='disabled')
        root.after(100, pump)

    def start(action, extra=None):
        if paramiko is None:
            messagebox.showerror(tr('error'), tr('no_paramiko'))
            return
        try:
            port = int(fields['port'].get())
        except ValueError:
            messagebox.showerror(tr('error'), '请输入有效的端口号。')
            return
        host, user, password = fields['host'].get().strip(), fields['user'].get().strip(), fields['password'].get()
        try:
            gateway = checked_gateway(fields['gateway'].get())
        except InstallError as exc:
            messagebox.showerror(tr('error'), str(exc))
            return
        for widget in widgets:
            widget.configure(state='disabled')
        log('--- ' + time.strftime('%H:%M:%S') + ' ' + tr('busy'))

        def ask_no_iphone_ui(want_rec=False):
            done = threading.Event()
            box = {'val': None}

            def _prompt():
                dlg = tk.Toplevel(root)
                dlg.title(APP_NAME + ' - 未检测到 iPhone')
                dlg.transient(root)
                dlg.grab_set()
                dlg.resizable(False, False)
                body = ttk.Frame(dlg, padding=14)
                body.pack(fill='both', expand=True)
                ttk.Label(
                    body,
                    text='前置检测未在车机中发现 iPhone（当前未插线，或车机 USB 未识别到手机）。\n'
                         '不用插手机也能导出全量车机环境与 MOST 日志，请选择操作：',
                    wraplength=480, justify='left',
                ).pack(anchor='w', pady=(0, 10))

                def pick(val):
                    box['val'] = val
                    dlg.destroy()

                dlg.protocol('WM_DELETE_WINDOW', lambda: pick(None))
                b1_txt = '直接静态导出（跳过 15 秒录制，推荐）' if want_rec else '直接静态导出当前车机日志（推荐）'
                ttk.Button(body, text=b1_txt, command=lambda: pick('skip_rec')).pack(fill='x', pady=2)
                ttk.Button(body, text='继续并录 15 秒（仅测原车 MOST 旋钮 / 音量 / 方向盘）',
                           command=lambda: pick('record_anyway')).pack(fill='x', pady=2)
                ttk.Button(body, text='我先插好手机，等 10 秒后点此重试检测',
                           command=lambda: pick('retry')).pack(fill='x', pady=2)
                ttk.Button(body, text='取消保存', command=lambda: pick(None)).pack(fill='x', pady=(6, 0))
                dlg.wait_window()
                done.set()

            root.after(0, _prompt)
            done.wait()
            return box['val']

        def work():
            nbt = None
            try:
                nbt = Nbt(host, port, user, password=password or None, key_file=args.key, log=log)
                if action == 'probe':
                    res = probe_vehicle_recommendation(nbt, log)
                    messages.put(('\0probe_result', res))
                elif action == 'logs':
                    target_zip, record_knob, user_report = extra
                    ok = save_logs(nbt, log, target_zip, args.root, record_knob=record_knob,
                                   host=host, gateway=gateway, ask_no_iphone=ask_no_iphone_ui,
                                   user_report=user_report)
                    if ok:
                        messages.put(('\0logs_saved', target_zip))
                elif action == 'install':
                    pname, mmode, opts = extra if (isinstance(extra, tuple) and len(extra) == 3) else (extra or 'payload', 'auto', None)
                    install(nbt, log, args.root, gateway=gateway, payload_name=pname, most_mode=mmode, options=opts)
                else:
                    uninstall(nbt, log, args.root)
            except InstallError as exc:
                log('%s: %s' % (tr('error'), exc))
            except Exception as exc:  # unexpected: show it instead of dying silently
                log('%s: %s: %s' % (tr('error'), type(exc).__name__, exc))
            finally:
                if nbt:
                    nbt.close()
                messages.put('\0done')

        threading.Thread(target=work, daemon=True).start()

    def do_search():
        host = fields['host'].get().strip()
        for widget in widgets:
            widget.configure(state='disabled')
        log(tr('gateway_searching'))

        def work():
            found = find_gateway(host)
            if found:
                messages.put('\0gateway ' + found)
                log(tr('gateway_search_found') % found)
            else:
                log(tr('gateway_search_none'))
            messages.put('\0done')

        threading.Thread(target=work, daemon=True).start()

    search = ttk.Button(frame, text=tr('gateway_search'), command=do_search)
    search.grid(row=5, column=2, sticky='w', padx=(8, 0), pady=2)
    widgets.append(search)

    def do_probe():
        start('probe')

    def do_uninstall():
        if messagebox.askyesno(APP_NAME, tr('confirm_uninstall')):
            start('uninstall')

    def do_logs():
        dlg = tk.Toplevel(root)
        dlg.title(APP_NAME + ' - 保存诊断日志')
        dlg.transient(root)
        dlg.grab_set()
        dlg.resizable(False, False)
        body = ttk.Frame(dlg, padding=14)
        body.pack(fill='both', expand=True)

        ttk.Label(
            body,
            text='全只读抓取车机日志、MOST/DSI/功放/屏幕指纹与中文体检报告（自动隐藏 VIN 与蓝牙地址后段）。',
            wraplength=500, justify='left',
        ).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))

        rec_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            body,
            text='同时进行 15 秒「现场旋钮/按键/音量录制」（推荐用于排查旋钮失灵或切歌反了）',
            variable=rec_var,
        ).grid(row=1, column=0, columnspan=2, sticky='w', pady=(0, 8))

        ttk.Label(body, text='车型与年份（选填）').grid(row=2, column=0, sticky='w', pady=3)
        car_var = tk.StringVar(value='')
        ttk.Entry(body, textvariable=car_var, width=42).grid(row=2, column=1, sticky='ew', padx=(8, 0), pady=3)

        ttk.Label(body, text='遇到的问题（选填）').grid(row=3, column=0, sticky='w', pady=3)
        issue_var = tk.StringVar(value='')
        issue_combo = ttk.Combobox(
            body, textvariable=issue_var, width=40,
            values=[
                '',
                '无声音 / 声音杂音',
                'iDrive 旋钮或方向键失灵 / 方向错乱',
                '方向盘滚轮 / 音量键无效',
                '黑屏 / 进不去 CarPlay 界面',
                '拔插或亮屏后断连 / 回到原车音乐',
                '一切正常，仅协助收集车型日志',
            ],
        )
        issue_combo.grid(row=3, column=1, sticky='ew', padx=(8, 0), pady=3)

        result = {'ok': False}

        def on_go():
            result['ok'] = True
            dlg.destroy()

        btn_row = ttk.Frame(body)
        btn_row.grid(row=4, column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(btn_row, text='选择保存位置并开始', command=on_go).pack(side='left', padx=(0, 8))
        ttk.Button(btn_row, text='取消', command=dlg.destroy).pack(side='left')
        dlg.wait_window()
        if not result['ok']:
            return

        target = filedialog.asksaveasfilename(title='保存诊断日志', defaultextension='.zip',
                                              filetypes=[('ZIP 压缩文件', '*.zip')],
                                              initialfile='nbt-aa-logs-%s.zip' % time.strftime('%Y%m%d-%H%M%S'))
        if target:
            urep = {'car': car_var.get().strip(), 'issue': issue_var.get().strip()}
            start('logs', (target, bool(rec_var.get()), urep))

    def do_reboot():
        if not messagebox.askyesno(APP_NAME, tr('confirm_reboot')):
            return
        host = fields['host'].get().strip() or DEFAULT_HOST
        try:
            gateway = checked_gateway(fields['gateway'].get())
        except InstallError as exc:
            messagebox.showerror(tr('error'), str(exc))
            return
        for widget in widgets:
            widget.configure(state='disabled')
        log('--- ' + time.strftime('%H:%M:%S') + ' ' + tr('rebooting'))

        def work():
            try:
                gw = gateway
                if not gw:
                    log(tr('gateway_searching'))
                    gw = find_gateway(host)
                    if not gw:
                        raise InstallError(tr('gateway_search_none'))
                    messages.put('\0gateway ' + gw)
                    log(tr('gateway_search_found') % gw)
                reboot_via_hsfz(gw, log)
            except InstallError as exc:
                log('%s: %s' % (tr('error'), exc))
            except Exception as exc:
                log('%s: %s: %s' % (tr('error'), type(exc).__name__, exc))
            finally:
                messages.put('\0done')

        threading.Thread(target=work, daemon=True).start()

    def do_install():
        chosen = profile_map.get(fields['profile'].get(), 'payload')
        mmode = most_map.get(fields['most'].get(), 'auto')
        opts = None
        if chosen == 'payload_upstream':
            raw_opts = {
                'most_mode': mmode,
                'audio_mode': audio_map.get(fields['audio'].get(), 'upstream'),
                'vol3': opt_vol3.get(),
                'wheel1': opt_wheel1.get(),
                'usbfast': opt_usbfast.get(),
                'display1': opt_display1.get(),
            }
            for mkey, mvar in menu_vars.items():
                raw_opts[mkey] = mvar.get()
            opts = normalize_upstream_options(raw_opts, most_mode=mmode)
            most_txt, audio_txt, ext_txt, menu_txt = format_upstream_options_summary(opts)
            ok = messagebox.askyesno(
                APP_NAME,
                '即将刷入【2026.12.14.48 中文版（上游最新）】。\n\n'
                '• MOST 接口：%s\n'
                '• 音源通道：%s\n'
                '• 老车修复/增强：%s\n'
                '• 车机设置菜单：%s\n'
                '• 会自动保留网关与个人设置；如需回退可随时切回旧版重刷。\n\n'
                '确定继续安装吗？' % (most_txt, audio_txt, ext_txt, menu_txt)
            )
            if not ok:
                return
        start('install', (chosen, mmode, opts))

    for column, (label_txt, command) in enumerate([
        ('检测本车配置', do_probe),
        (tr('install'), do_install),
        (tr('uninstall'), do_uninstall),
        (tr('logs'), do_logs),
        (tr('reboot'), do_reboot),
    ]):
        button = ttk.Button(buttons, text=label_txt, command=command)
        button.grid(row=0, column=column, padx=(0, 8))
        widgets.append(button)
    try:
        up_mf = payload_dir('payload_upstream') / 'manifest.json'
        if up_mf.is_file():
            um = json.loads(up_mf.read_text(encoding='utf-8'))
            log('默认版本：%s（%d 个文件，全量防乱码汉化）' % (um.get('version', '?'), len(um['files'])))
            log('适配指引：首次使用建议先点「检测本车配置」（全只读）；新款 NBT 用默认原版预设即可，早期 001 老 NBT 选「早期老 NBT」预设。')
        leg_mf = payload_dir('payload') / 'manifest.json'
        if leg_mf.is_file():
            lm = json.loads(leg_mf.read_text(encoding='utf-8'))
            log('备用兜底：%s（%d 个文件，已内置全套 001 老车修复）' % (lm.get('version', '?'), len(lm['files'])))
    except Exception as exc:
        log('%s：安装文件：%s' % (tr('error'), exc))
    if paramiko is None:
        log(tr('no_paramiko'))
    pump()
    root.mainloop()


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_usage(self):
        return super().format_usage().replace('usage: ', '用法：', 1)

    def format_help(self):
        return super().format_help().replace('usage: ', '用法：', 1)

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, '%s：参数无效，请使用 --help 查看参数说明。\n' % self.prog)


def main():
    parser = ChineseArgumentParser(description=APP_NAME, add_help=False,
                                     usage='%(prog)s [选项]')
    parser._optionals.title = '选项'
    parser.add_argument('-h', '--help', action='help', help='显示帮助信息并退出')
    parser.add_argument('--cli', choices=['install', 'uninstall', 'logs', 'reboot'], help='使用命令行操作')
    parser.add_argument('--host', default=DEFAULT_HOST)
    parser.add_argument('--port', type=int, default=22)
    parser.add_argument('--user', default='root')
    parser.add_argument('--output', help='logs：日志 ZIP 文件的保存路径')
    parser.add_argument('--record-knob', action='store_true', help='logs：保存前进行 15 秒现场旋钮/按键录制')
    parser.add_argument('--force', action='store_true', help='install：重新写入所有文件')
    parser.add_argument('--gateway', default='', help='install：用于重启车机的车辆网关 IP 地址（默认自动搜索）')
    # development only: key login and installing below a test directory (e.g. in a QNX build VM)
    parser.add_argument('--key', help=argparse.SUPPRESS)
    parser.add_argument('--root', default='', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cli:
        try:
            run_cli(args)
        except InstallError as exc:
            sys.exit('%s: %s' % (tr('error'), exc))
    else:
        run_gui(args)


if __name__ == '__main__':
    main()
