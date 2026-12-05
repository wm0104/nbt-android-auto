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

ROOT = Path(__file__).resolve().parents[1]
TAG = 'v2026.12.04.13-fbab094a'
ASSET = 'NBT-AndroidAuto-Installer-2026.12.04.13-fbab094a-python.zip'
SHA256 = 'd25171c150a243c0010d5d64fbc0099bc6a525c4e05eaf7d1485c4611f560d69'


def verify_layout(original, translated):
    """Allow independent text models while preserving every functional binding."""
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
    used = set()
    for node in translated.iter('checkbox'):
        model = node.get('textModel')
        if model in added:
            if old_nodes[node.get('id')].get('textModel'):
                raise SystemExit('Existing dynamic text binding changed')
            used.add(model)
            node.attrib.pop('textModel')
    if used != set(added):
        raise SystemExit('Added text models must label existing checkboxes')
    for model in added.values():
        models.remove(model)
    for layout in (original, translated):
        for node in layout.iter():
            node.attrib.pop('text', None)
    if ET.tostring(original) != ET.tostring(translated):
        raise SystemExit('Chinese layout models/actions differ from the published native plugin')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='downloaded upstream Python installer ZIP')
    parser.add_argument('--version', default='2026.12.04.13-fbab094a-zh-CN-menus-fix2-audio3')
    parser.add_argument('--most-minor', type=int, choices=(2, 4), help='verified MOST interface minor version for this car')
    parser.add_argument('--audio-profile', choices=('upstream', 'legacy-b8'), default='upstream',
                        help='legacy-b8 is the car-tested audio profile for this MOST 4.2 car')
    args = parser.parse_args()
    if args.audio_profile == 'legacy-b8' and args.most_minor != 2:
        parser.error('legacy-b8 is prepared only for the verified MOST 4.2 car; use --most-minor 2')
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
        changed = []
        for entry in manifest['files']:
            relative = Path(entry['source'])
            # The HMI layout, language database, image database and descriptor are independent resources.
            if relative.parent == Path('plugin') and relative.name in resource_names:
                data = (resources / relative.name).read_bytes()
            elif entry['source'] == 'rt/boot.sh':
                data = (ROOT / 'scripts/nbt-aa-boot.sh').read_bytes().replace(b'\r\n', b'\n')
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
            'most_minor': args.most_minor,
            'audio_profile': args.audio_profile,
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
                readme.write('\n## 旧版车机的音频修复\n\n'
                             '保留中文及 MOST 4.2 修复，增加已经实车检查的 B8 音频兼容配置。\n'
                             'CarPlay 连接成功即自动选中手机音源，手机播放或暂停状态保持不变，无需手动点击播放声音。\n'
                             '返回原车菜单仍保持手机音源，拔线后释放并恢复原车音源。\n'
                             '2026-12-05 已保存到车机，经整机重启及重新连接后由用户确认可用。\n'
                             '方向盘控制和音量调节尚未完成修复，本配置不更改方向盘媒体键过滤。\n')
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
