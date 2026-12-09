"""Check the packaged installer, Chinese HMI resources and embedded Windows payload."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
import argparse

from package_chinese_release import ROOT, TAG
import patch_carplay_dyn_gain
import patch_carplay_usbfast
import patch_knob_vol3
import patch_legacy_wheel


def verify_manifest(manifest, read):
    assert manifest['localization']['upstream_tag'] == TAG
    for entry in manifest['files']:
        data = read(entry['source'])
        assert len(data) == entry['size'], entry['source']
        assert hashlib.sha256(data).hexdigest() == entry['sha256'], entry['source']
    profile = manifest['localization'].get('audio_profile')
    if profile is not None:
        assert read('rt/audio-profile') == (profile + '\n').encode('ascii')
        owner = read('rt/audio-owner.sh')
        assert owner.startswith(b'#!/bin/sh\n') and b'\r' not in owner
        assert b'--environment' in read('rt/boot.sh') and b'--run' in read('rt/boot.sh')
        if profile == 'legacy-b8':
            assert manifest['localization']['most_minor'] == 2
            assert manifest['localization']['candidate'] is False
            assert b'NBT_AA_MEDIA_OUT=input_stereo_3' in owner
            assert b'legacy_release' in owner
            assert b'legacy_publish_selection' in owner
            assert b'nbt-aa-listen' not in owner
            assert b'wheel-controls' in owner
    if manifest['localization'].get('wheel_controls') == 'prev-first':
        assert read('rt/wheel-controls') == b'prev-first\n'
        want_knob = (patch_knob_vol3.VOL3_SHA256
                     if manifest['localization'].get('volume_profile') == 'legacy-b8-dyn'
                     else patch_legacy_wheel.PATCHED_SHA256)
        assert hashlib.sha256(read('rt/nbt_knob')).hexdigest() == want_knob
    if manifest['localization'].get('display_profile') == 'connect':
        assert read('rt/display-profile') == b'connect\n'
        disp = read('rt/display-owner.sh')
        assert disp.startswith(b'#!/bin/sh\n') and b'\r' not in disp
        assert b'NBT_AA_FAVORITE=0' in read('rt/boot.sh')
    if manifest['localization'].get('volume_profile') == 'legacy-b8-dyn':
        want_carplay = (patch_carplay_usbfast.VOL3_USBFAST_SHA256
                        if manifest['localization'].get('usb_profile') == 'fast'
                        else patch_carplay_dyn_gain.PATCHED_SHA256)
        assert hashlib.sha256(read('rt/nbt_carplay')).hexdigest() == want_carplay
        assert read('rt/cluster-off') == b''
        assert read('rt/trip.off') == b''
        assert b'NBT_TRIP=0' in read('rt/boot.sh')
        assert b'vol-owner.sh' not in read('rt/boot.sh')
    xml = ET.fromstring(read('plugin/NbtAndroidAuto.xml'))
    assert xml.find('pluginApp').get('applicationType') == 'OnlineServices'
    models = {node.get('id'): node for node in xml.iter('textIdModel')}
    for checkbox in xml.iter('checkbox'):
        assert checkbox.get('textModel'), 'Checkbox needs a Unicode text resource model: ' + checkbox.get('id')
        assert checkbox.get('textModel') in models
    for node in xml.iter():
        text = node.get('text')
        if text is not None:
            assert text.isascii(), 'Inline XML text is read as Latin-1 by the NBT: ' + text
    with zipfile.ZipFile(io.BytesIO(read('plugin/NbtAndroidAuto_ALL_Texts.zip'))) as texts:
        assert 'zh-CN.txt' in texts.namelist()
        for name in texts.namelist():
            entries = dict(line.split('=', 1) for line in texts.read(name).decode('utf-8').splitlines())
            assert len(entries) == 94, name  # 93 text IDs and the locale declaration
            assert entries['5'] == '设备已连接'
            assert entries['73'] == ' ' * 30 + '设备已连接'
            for key, value in entries.items():
                if key not in ('100000', '1', '57', '58'):
                    assert re.search('[\u4e00-\u9fff]', value), (name, key)
            for checkbox in xml.iter('checkbox'):
                text_id = models[checkbox.get('textModel')].get('textId')
                assert re.search('[\u4e00-\u9fff]', entries[text_id]), (name, checkbox.get('id'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-windows', action='store_true')
    args = parser.parse_args()
    payload = ROOT / 'installer/payload'
    local_manifest = json.loads((payload / 'manifest.json').read_text(encoding='utf-8'))
    package = ROOT / 'release' / ('NBT-AndroidAuto-Installer-' + local_manifest['version'] + '-python.zip')
    with zipfile.ZipFile(package) as archive:
        prefix = 'NBT-AndroidAuto-Installer/'
        manifest = json.loads(archive.read(prefix + 'payload/manifest.json'))
        verify_manifest(manifest, lambda name: archive.read(prefix + 'payload/' + name))
        assert '互联驾驶'.encode() in archive.read(prefix + 'nbt_aa_installer.py')
        assert '汉化范围'.encode() in archive.read(prefix + 'README.md')

    verify_manifest(manifest, lambda name: (payload / name).read_bytes())
    if manifest['localization'].get('most_minor') is not None:
        assert (payload / 'rt/most-minor').read_text().strip() == str(manifest['localization']['most_minor'])
        assert b'export NBT_MOST_MINOR=' in (payload / 'rt/boot.sh').read_bytes()
    spec = importlib.util.spec_from_file_location('chinese_installer', ROOT / 'installer/nbt_aa_installer.py')
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    assert installer.load_manifest()['version'] == manifest['version']
    print('Python installer, payload checksums, Unicode checkbox bindings and 93 text IDs verified.')

    windows = ROOT / 'release' / 'NBT-AndroidAuto-Zh-CN.exe'
    if not windows.is_file():
        windows = ROOT / 'release' / ('NBT-AndroidAuto-Installer-' + manifest['version'] + '.exe')
    if args.require_windows:
        assert windows.is_file(), 'Windows EXE missing for ' + manifest['version']
    if windows.is_file():
        from PyInstaller.archive.readers import CArchiveReader
        reader = CArchiveReader(str(windows))
        names = {name.replace('\\', '/'): name for name in reader.toc}
        embedded = json.loads(reader.extract(names['payload/manifest.json']))
        assert embedded == manifest
        verify_manifest(embedded, lambda name: reader.extract(names['payload/' + name]))
        assert '中文安装器'.encode() in reader.extract(names['nbt_aa_installer'])
        print('Windows EXE embedded installer and payload match the verified Chinese package.')


if __name__ == '__main__':
    main()
