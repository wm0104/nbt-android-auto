"""Check the packaged installer, Chinese HMI resources and embedded Windows payload."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

from package_chinese_release import ROOT, TAG


def verify_manifest(manifest, read):
    assert manifest['localization']['upstream_tag'] == TAG
    for entry in manifest['files']:
        data = read(entry['source'])
        assert len(data) == entry['size'], entry['source']
        assert hashlib.sha256(data).hexdigest() == entry['sha256'], entry['source']
    xml = ET.fromstring(read('plugin/NbtAndroidAuto.xml'))
    assert xml.find('pluginApp').get('applicationType') == 'OnlineServices'
    for node in xml.iter():
        text = node.get('text')
        if text is not None:
            assert re.search('[\u4e00-\u9fff]', text) or text == 'CarPlay / Android Auto', text
    with zipfile.ZipFile(io.BytesIO(read('plugin/NbtAndroidAuto_ALL_Texts.zip'))) as texts:
        assert 'zh-CN.txt' in texts.namelist()
        for name in texts.namelist():
            entries = dict(line.split('=', 1) for line in texts.read(name).decode('utf-8').splitlines())
            assert len(entries) == 77, name  # 76 text IDs and the locale declaration
            assert entries['5'] == '设备已连接'
            assert entries['73'] == ' ' * 30 + '设备已连接'
            for key, value in entries.items():
                if key not in ('100000', '1', '57', '58'):
                    assert re.search('[\u4e00-\u9fff]', value), (name, key)


def main():
    package = next((ROOT / 'release').glob('*-zh-CN-menus-python.zip'))
    with zipfile.ZipFile(package) as archive:
        prefix = 'NBT-AndroidAuto-Installer/'
        manifest = json.loads(archive.read(prefix + 'payload/manifest.json'))
        verify_manifest(manifest, lambda name: archive.read(prefix + 'payload/' + name))
        assert '互联驾驶'.encode() in archive.read(prefix + 'nbt_aa_installer.py')
        assert '汉化范围'.encode() in archive.read(prefix + 'README.md')

    payload = ROOT / 'installer/payload'
    verify_manifest(manifest, lambda name: (payload / name).read_bytes())
    spec = importlib.util.spec_from_file_location('chinese_installer', ROOT / 'installer/nbt_aa_installer.py')
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    assert installer.load_manifest()['version'] == manifest['version']
    print('Python installer, payload checksums, Chinese menus and 76 text IDs verified.')

    windows = list((ROOT / 'release').glob('*-zh-CN-menus.exe'))
    if windows:
        from PyInstaller.archive.readers import CArchiveReader
        reader = CArchiveReader(str(windows[0]))
        names = {name.replace('\\', '/'): name for name in reader.toc}
        embedded = json.loads(reader.extract(names['payload/manifest.json']))
        assert embedded == manifest
        verify_manifest(embedded, lambda name: reader.extract(names['payload/' + name]))
        assert '中文安装器'.encode() in reader.extract(names['nbt_aa_installer'])
        print('Windows EXE embedded installer and payload match the verified Chinese package.')


if __name__ == '__main__':
    main()
