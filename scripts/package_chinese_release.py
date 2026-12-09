"""Localize the verified valinet release's independent HMI resources and package its installer.

The published native programs are verified and copied byte for byte. Their own overlays and
instrument-cluster strings require a QNX source build to use the translations in this checkout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import patch_carplay_dyn_gain
import patch_carplay_usbfast
import patch_knob_vol3
import patch_legacy_wheel

ROOT = Path(__file__).resolve().parents[1]
TAG = 'v2026.12.04.13-fbab094a'
ASSET = 'NBT-AndroidAuto-Installer-2026.12.04.13-fbab094a-python.zip'
SHA256 = 'd25171c150a243c0010d5d64fbc0099bc6a525c4e05eaf7d1485c4611f560d69'


REMOVED_CHECKBOX_IDS = frozenset({'823', '824', '837', '834', '833', '840', '835', '836'})


def verify_layout(original, translated):
    """Allow independent text models and pruned unused checkboxes while preserving all bindings."""
    old_ids = {node.get('id') for node in original.iter() if node.get('id') and node.tag != 'property'}
    ids = [node.get('id') for node in translated.iter() if node.get('id') and node.tag != 'property']
    if len(ids) != len(set(ids)):
        raise SystemExit('Duplicate HMI resource ID')
    models = translated.find('pluginApp/models')
    added = {node.get('id'): node for node in models if node.get('id') not in old_ids}
    for model in added.values():
        if model.tag != 'textIdModel' or set(model.attrib) != {'id', 'textId', 'preinst'} or model.get('preinst') != 'false':
            raise SystemExit('Only static text resource models may be added to the published plugin')
    old_nodes = {node.get('id'): node for node in original.iter() if node.get('id')}
    # Strip the intentionally pruned checkboxes from original before structural comparison
    for parent in original.iter():
        for child in list(parent):
            if child.tag == 'checkbox' and child.get('id') in REMOVED_CHECKBOX_IDS:
                parent.remove(child)
    for node in translated.iter('checkbox'):
        if node.get('id') in REMOVED_CHECKBOX_IDS:
            raise SystemExit('Pruned checkbox still present: ' + node.get('id'))
        model = node.get('textModel')
        if model in added:
            if old_nodes[node.get('id')].get('textModel'):
                raise SystemExit('Existing dynamic text binding changed')
            node.attrib.pop('textModel')
    for model in added.values():
        models.remove(model)
    for layout in (original, translated):
        for node in layout.iter():
            node.attrib.pop('text', None)
            node.text = (node.text or '').strip() or None
            node.tail = None
    if ET.tostring(original) != ET.tostring(translated):
        raise SystemExit('Chinese layout models/actions differ from the published native plugin')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='downloaded upstream Python installer ZIP')
    parser.add_argument('--version', default='2026.12.04.13-fbab094a-zh-CN-menus-fix2-audio3-wheel1-display1-wake1-vol3-usbfast1')
    parser.add_argument('--most-minor', type=int, choices=(2, 4), help='verified MOST interface minor version for this car')
    parser.add_argument('--audio-profile', choices=('upstream', 'legacy-b8'), default='upstream',
                        help='legacy-b8 is the car-tested audio profile for this MOST 4.2 car')
    parser.add_argument('--wheel-controls', choices=('upstream', 'prev-first'), default='upstream',
                        help='prev-first enables car-verified left=previous / right=next steering-wheel controls')
    parser.add_argument('--display-profile', choices=('upstream', 'connect'), default='upstream',
                        help='connect enables car-verified automatic CarPlay entry on USB connect and return on unplug')
    parser.add_argument('--volume-profile', choices=('upstream', 'legacy-b8-dyn'), default='upstream',
                        help='legacy-b8-dyn enables car-verified 30-step pure-USB CarPlay dynamic volume-to-zero')
    parser.add_argument('--usb-profile', choices=('upstream', 'fast'), default='upstream',
                        help='fast enables car-verified pure-USB connection speed patch (usbfast1, 13.91s -> 7.75s)')
    args = parser.parse_args()
    if args.audio_profile == 'legacy-b8' and args.most_minor != 2:
        parser.error('legacy-b8 is prepared only for the verified MOST 4.2 car; use --most-minor 2')
    if args.wheel_controls == 'prev-first' and args.audio_profile != 'legacy-b8':
        parser.error('wheel-controls=prev-first requires --audio-profile legacy-b8')
    if args.volume_profile == 'legacy-b8-dyn' and args.audio_profile != 'legacy-b8':
        parser.error('volume-profile=legacy-b8-dyn requires --audio-profile legacy-b8')
    with tempfile.TemporaryDirectory(prefix='nbt-zh-') as folder:
        temp = Path(folder)
        archive = args.archive or temp / ASSET
        if not args.archive:
            url = 'https://github.com/valinet/nbt-android-auto/releases/download/' + TAG + '/' + ASSET
            urllib.request.urlretrieve(url, archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
            raise SystemExit('Upstream release archive SHA-256 mismatch')

        package = temp / 'package'
        payload = package / 'payload'
        payload.mkdir(parents=True)
        with zipfile.ZipFile(archive) as source:
            manifests = [n for n in source.namelist() if n.endswith('/payload/manifest.json')]
            if len(manifests) != 1:
                raise SystemExit('Expected exactly one upstream payload manifest')
            prefix = manifests[0][:-len('manifest.json')]
            manifest = json.loads(source.read(manifests[0]))
            for entry in manifest['files']:
                relative = Path(entry['source'])
                if relative.is_absolute() or '..' in relative.parts or ':' in str(relative):
                    raise SystemExit('Unsafe upstream payload path')
                data = source.read(prefix + entry['source'])
                if len(data) != entry['size'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
                    raise SystemExit('Upstream payload checksum mismatch: ' + entry['source'])
                target = payload / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

        resources = temp / 'resources'
        subprocess.run([sys.executable, str(ROOT / 'src/idrive/make_aa_entry_resources.py'), str(resources)], check=True)
        original_layout = ET.parse(payload / 'plugin/NbtAndroidAuto.xml').getroot()
        translated_layout = ET.parse(resources / 'NbtAndroidAuto.xml').getroot()
        verify_layout(original_layout, translated_layout)
        resource_names = ('NbtAndroidAuto.xml', 'NbtAndroidAuto.manifest',
                          'NbtAndroidAuto_ALL_Texts.zip', 'NbtAndroidAuto_ALL_Images.zip')
        upstream_knob = (payload / 'rt/nbt_knob').read_bytes()
        changed = []
        patched_programs = []
        for entry in manifest['files']:
            relative = Path(entry['source'])
            # The HMI layout, language database, image database and descriptor are independent resources.
            if relative.parent == Path('plugin') and relative.name in resource_names:
                data = (resources / relative.name).read_bytes()
            elif entry['source'] == 'rt/boot.sh':
                data = (ROOT / 'scripts/nbt-aa-boot.sh').read_bytes().replace(b'\r\n', b'\n')
            elif entry['source'] == 'rt/nbt_knob' and args.wheel_controls == 'prev-first':
                if args.volume_profile == 'legacy-b8-dyn':
                    data = patch_knob_vol3.patch_knob_vol3(upstream_knob)
                else:
                    data = patch_legacy_wheel.patch_knob(upstream_knob)
                patched_programs.append('rt/nbt_knob')
            elif entry['source'] == 'rt/nbt_carplay' and (args.volume_profile == 'legacy-b8-dyn' or args.usb_profile == 'fast'):
                data = (payload / relative).read_bytes()
                if args.volume_profile == 'legacy-b8-dyn':
                    data = patch_carplay_dyn_gain.patch_carplay(data)
                if args.usb_profile == 'fast':
                    data = patch_carplay_usbfast.patch_carplay(data)
                patched_programs.append('rt/nbt_carplay')
            else:
                continue
            target = payload / relative
            if target.read_bytes() != data:
                target.write_bytes(data)
                changed.append(entry['source'])
            entry['size'] = len(data)
            entry['sha256'] = hashlib.sha256(data).hexdigest()
        if args.most_minor is not None:
            data = ('%d\n' % args.most_minor).encode('ascii')
            (payload / 'rt/most-minor').write_bytes(data)
            boot = next(e for e in manifest['files'] if e['source'] == 'rt/boot.sh')
            manifest['files'].append({'source': 'rt/most-minor', 'target': boot['target'].rsplit('/', 1)[0] + '/most-minor',
                                      'mode': '644', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        boot = next(e for e in manifest['files'] if e['source'] == 'rt/boot.sh')
        runtime_target = boot['target'].rsplit('/', 1)[0]
        additions = {
            'audio-profile': ((args.audio_profile + '\n').encode('ascii'), '644'),
            'audio-owner.sh': ((ROOT / 'scripts/nbt-aa-audio-owner.sh').read_bytes().replace(b'\r\n', b'\n'), '700'),
        }
        if args.wheel_controls == 'prev-first':
            additions['wheel-controls'] = (b'prev-first\n', '644')
        if args.display_profile == 'connect':
            additions['display-profile'] = (b'connect\n', '644')
            additions['display-owner.sh'] = ((ROOT / 'scripts/nbt-aa-display-owner.sh').read_bytes().replace(b'\r\n', b'\n'), '700')
        if args.volume_profile == 'legacy-b8-dyn':
            additions['cluster-off'] = (b'', '644')
            additions['trip.off'] = (b'', '644')
        for name, (data, mode) in additions.items():
            (payload / 'rt' / name).write_bytes(data)
            manifest['files'].append({'source': 'rt/' + name, 'target': runtime_target + '/' + name,
                                      'mode': mode, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        manifest['version'] = args.version
        manifest['localization'] = {
            'language': 'zh-CN',
            'upstream_tag': TAG,
            'upstream_archive_sha256': SHA256,
            'native_ui': 'upstream',
            'changed_resources': changed,
            'patched_programs': patched_programs,
            'most_minor': args.most_minor,
            'audio_profile': args.audio_profile,
            'wheel_controls': args.wheel_controls,
            'display_profile': args.display_profile,
            'volume_profile': args.volume_profile,
            'usb_profile': args.usb_profile,
            'candidate': False,
        }
        (payload / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        for name in ('nbt_aa_installer.py', 'requirements.txt', 'README.md'):
            shutil.copyfile(ROOT / 'installer' / name, package / name)
        with (package / 'README.md').open('a', encoding='utf-8') as readme:
            readme.write('\n## 此安装包的汉化范围\n\n'
                         '基础版本为 valinet 的 ' + TAG + '。安装器和车机插件菜单、设置、连接状态已汉化。\n'
                         '行程和音量浮窗、仪表电话列表沿用上游程序的显示语言。这些程序的中文源码已补齐，'
                         '完整汉化需要使用 QNX 工具链重新编译。\n')
            if args.most_minor is not None:
                readme.write('此修复包包含 MOST 4.%d 兼容配置，适用于已确认使用该接口版本的车机。\n' % args.most_minor)
            if args.audio_profile == 'legacy-b8':
                readme.write('\n## 旧版 NBT 车机全套兼容修复\n\n'
                             '保留中文菜单与 MOST 4.2 修复，包含以下已实车持久化并整机重启验收的功能：\n'
                             '- B8 自动音源与熄火唤醒恢复（audio3 / wake1）：插线自动选中 CarPlay 声音且不改播放状态，返回原车菜单仍保持手机音源，熄火再开自动重建 B8，拔线恢复原车。\n')
                if args.wheel_controls == 'prev-first':
                    readme.write('- 方向盘控制（wheel1）：左箭头上一首、右箭头下一首，滚轮选择并按下执行。\n')
                if args.display_profile == 'connect':
                    readme.write('- 插线自动进入 CarPlay（display1）：新连接自动切入一次，主动退回原车不抢回，拔线自动回原车。\n')
                if args.volume_profile == 'legacy-b8-dyn':
                    readme.write('- 纯 USB 动态音量降到 0 静音与零进程去卡顿（vol3 / opt1）：音量逻辑直接内嵌于 nbt_knob，无额外进程与第二 MOST 客户端；中控与方向盘支持 30 档柔和曲线降到彻底静音，同时停用非全液晶仪表箭头与行程浮窗轮询。\n')
                if args.usb_profile == 'fast':
                    readme.write('- 纯 USB 连接提速（usbfast1）：优化 4 处 USB 枚举与 iPod 清理等待，不动音视频管道，实车首帧连接耗时由 13.91s 降至 7.75s（0 丢帧）。\n')
        for name in ('LICENSE', 'LICENSE-GPL-3.0.txt', 'LICENSE-Noto.txt', 'NOTICE.md'):
            license_path = payload / 'licenses' / name
            license_path.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, license_path)

        # Replace the ignored local payload only after the upstream checks and resource generation succeed.
        installed_payload = ROOT / 'installer/payload'
        if installed_payload.resolve() != ROOT.resolve() / 'installer/payload':
            raise SystemExit('Installer payload resolves outside its build directory')
        if installed_payload.exists():
            shutil.rmtree(installed_payload)
        shutil.copytree(payload, installed_payload)
        release = ROOT / 'release'
        release.mkdir(exist_ok=True)
        destination = release / ('NBT-AndroidAuto-Installer-' + args.version + '-python.zip')
        with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as output:
            for path in sorted(package.rglob('*')):
                if path.is_file():
                    output.write(path, 'NBT-AndroidAuto-Installer/' + path.relative_to(package).as_posix())
        print('Verified upstream native programs and packaged Chinese HMI resources:', destination.name)


if __name__ == '__main__':
    main()
