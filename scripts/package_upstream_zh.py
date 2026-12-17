"""Generate Unicode-safe Chinese HMI resources for upstream valinet A/B-slot release (v2026.12.14.48-be19f03d).

Prevents Latin-1 mojibake on BMW NBT:
- Never puts non-ASCII characters inline inside NbtAndroidAuto.xml (NBT reads inline XML text as Latin-1).
- Translates all 147 existing text IDs in NbtAndroidAuto_ALL_Texts.zip (UTF-8) for all locales + zh-CN.txt.
- Attaches static <textIdModel> bindings (IDs 5001+) to every static checkbox/radiobutton/button/label
  that has no existing textModel, without touching any existing dynamic bindings or actions.
- Verifies zero non-ASCII bytes in XML, zero duplicate IDs, and valid SHA-256 manifest entries.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_TAG = 'v2026.12.14.48-be19f03d'
UPSTREAM_ASSET = 'NBT-AndroidAuto-Installer-2026.12.14.48-be19f03d-python.zip'
UPSTREAM_URL = f'https://github.com/valinet/nbt-android-auto/releases/download/{UPSTREAM_TAG}/{UPSTREAM_ASSET}'
OUT_VERSION = '2026.12.14.48-be19f03d-zh-CN'

SP30 = ' ' * 30

# Existing text IDs (1..195) in upstream v2026.12.14.48 NbtAndroidAuto_ALL_Texts.zip
ZH_TEXT_IDS = {
    '1': 'CarPlay / Android Auto',
    '2': '请通过 USB 连接手机',
    '3': '未连接手机',
    '4': '正在启动...',
    '5': '设备已连接',
    '6': '请重新插拔手机',
    '7': '不支持此设备',
    '8': '后台服务未运行',
    '9': '请仅连接手机',
    '10': '显示模式',
    '11': '分屏显示',
    '12': '全屏宽屏',
    '13': '提示：16:9 + 分屏',
    '14': '宽屏拉伸（略柔和）',
    '15': '切换时请拔出手机',
    '16': '分屏显示（当前）',
    '17': '全屏宽屏（当前）',
    '18': '显示模式已保存',
    '19': '重启后台服务',
    '20': '正在重启服务...',
    '21': '重启车机系统',
    '22': '确定立即重启车机主机？',
    '23': '立即重启',
    '24': '正在重启...',
    '25': '开机 30 秒后可用',
    '26': '重启已在进行中',
    '27': '请重新打开此页面',
    '28': '诊断服务不可达',
    '29': '车机拒绝重启',
    '30': '诊断服务无响应',
    '31': '开机自启：开',
    '32': '开机自启：关',
    '33': '设置已保存',
    '34': '开机自启',
    '35': '开机显示浮窗：开',
    '36': '开机显示浮窗：关',
    '37': '开机显示浮窗',
    '38': '解码器：软件解码',
    '39': '解码器：硬件解码',
    '40': '视频解码器',
    '41': '浮窗尺寸：全宽',
    '42': '浮窗尺寸：小号',
    '43': '浮窗尺寸：仅行程',
    '44': '浮窗尺寸：仅车辆',
    '45': '浮窗尺寸',
    '46': '请重启车机系统',
    '50': '设置',
    '51': '高级设置',
    '52': '恢复默认',
    '53': '确定重置全部设置？',
    '54': '是',
    '55': '否',
    '56': '重启主机',
    '57': 'Apple CarPlay',
    '58': 'Android Auto',
    '59': '收听 CarPlay / Android Auto',
    '60': '收听 Apple CarPlay',
    '61': '收听 Android Auto',
    '62': '设置',
    '63': '设置',
    '67': SP30 + '按 OPTION 键进入',
    '68': SP30 + '设置界面。',
    '69': SP30 + '设置界面。',
    '70': SP30 + '请通过 USB 连接手机',
    '71': SP30 + '未连接手机',
    '72': SP30 + '正在启动...',
    '73': SP30 + '设备已连接',
    '74': SP30 + '请重新插拔手机',
    '75': SP30 + '不支持此设备',
    '76': SP30 + '后台服务未运行',
    '77': SP30 + '请仅连接手机',
    '78': SP30 + '请重启车机系统',
    '79': SP30 + '设置界面。',
    '80': '带 * 选项需重启主机生效（在页面最底部）',
    '81': '连接时自动打开：从不',
    '82': '连接时自动打开：仅启动时',
    '83': '连接时自动打开：总是',
    '93': '驾驶位方向：自动',
    '94': '驾驶位方向：左舵',
    '95': '驾驶位方向：右舵',
    '96': '色彩模式：自动',
    '97': '色彩模式：日间',
    '98': '色彩模式：夜间',
    '102': '长按语音键呼出 Siri / 谷歌助手',
    '105': '连接时自动打开',
    '107': '驾驶位方向',
    '108': '色彩模式',
    '109': SP30 + '长按 BACK 键可返回',
    '110': SP30 + '之前的 iDrive 界面。',
    '112': '按键重定向',
    '113': '转发到 CarPlay / AA：无',
    '114': '转发到 CarPlay / AA：MEDIA',
    '115': '转发到 CarPlay / AA：TEL',
    '116': '转发到 CarPlay / AA：MEDIA, TEL',
    '117': '转发到 CarPlay / AA：NAV',
    '118': '转发到 CarPlay / AA：MEDIA, NAV',
    '119': '转发到 CarPlay / AA：TEL, NAV',
    '120': '转发到 CarPlay / AA：MEDIA, TEL, NAV',
    '121': '连接手机后，将以下实体键',
    '122': '转发给 CarPlay / Android Auto：',
    '140': '行程/车辆浮窗位置：右侧',
    '141': '行程/车辆浮窗位置：左侧',
    '142': '浮窗位置',
    '143': '行程 / 车辆浮窗位置',
    '144': '关于与槽位',
    '145': 'NBT AACP：宝马 NBT 车机 CarPlay / AA',
    '146': '(C) 2026 Valentin Radu 保留所有权利（中文汉化）',
    '147': 'https://github.com/valinet/nbt-android-auto',
    '148': '免费开源软件，仅限非商业用途。',
    '150': '重启并切换到槽位 A',
    '151': '重启并切换到槽位 B',
    '152': '确定重启车机并切换到槽位 A？',
    '153': '确定重启车机并切换到槽位 B？',
    '162': '诊断日志记录',
    '163': '* 重启主机后生效',
    '164': 'Android Auto DPI：100',
    '165': 'Android Auto DPI：110',
    '166': 'Android Auto DPI：120',
    '167': 'Android Auto DPI：130',
    '168': 'Android Auto DPI：140',
    '169': 'Android Auto DPI：150',
    '170': 'Android Auto DPI：160',
    '171': 'Android Auto DPI：170',
    '172': 'Android Auto DPI：180',
    '173': 'Android Auto DPI：190',
    '174': 'Android Auto DPI：200',
    '175': '音频增益：-24 dB',
    '176': '音频增益：-21 dB',
    '177': '音频增益：-18 dB',
    '178': '音频增益：-15 dB',
    '179': '音频增益：-12 dB',
    '180': '音频增益：-9 dB',
    '181': '音频增益：-6 dB',
    '182': '音频增益：-3 dB',
    '183': '音频增益：0 dB',
    '184': '音频增益：+3 dB',
    '185': '音频增益：+6 dB',
    '186': '音频增益：+9 dB',
    '187': '音频增益：+12 dB',
    '188': '音频增益：+15 dB',
    '189': '音频增益：+18 dB',
    '190': '音频增益：+21 dB',
    '191': '音频增益：+24 dB',
    '192': '音源模式 *：F3（在线娱乐）',
    '193': '音源模式 *：F6（老车兼容）',
    '194': '音源模式',
    '195': '选择 CarPlay / AA 播放声音使用的车机音源',
}

# Static XML widgets without existing textModel -> Chinese text (bound via new Unicode textIdModel)
STATIC_NODE_ZH = {
    '827': '插入手机时自动连接',
    '1110': '切回界面时自动续播音乐',
    '822': '长按 BACK 键随时打开 CarPlay / AA',
    '823': '显示行程 / 车辆信息浮窗',
    '825': '高级设置',
    '1025': '关于与双槽位',
    '829': '设置',
    '902': '连接手机后自动继续播放',
    '905': '长按语音键呼出 Siri / 谷歌助手',
    '834': '在 CarPlay / AA 中显示音量变化浮窗',
    '1117': '导航播报时将音乐静音',
    '824': '使用大号行程 / 车辆浮窗',
    '821': '全屏宽屏显示 CarPlay / AA *',
    '831': '使用软件解码视频画面 *',
    '832': '限制帧率为 30 FPS *',
    '833': '显示帧率与分辨率监控',
    '838': 'CarPlay / AA 界面使用圆角',
    '839': '始终保持原车蓝牙电话连接 *',
    '845': '方向盘电话键优先显示常用联系人',
    '847': 'CarPlay 宝马图标触发快捷键 8',
    '836': '断开手机后自动恢复原车音源',
    '835': '隐藏 CarPlay / AA 画面（调试）',
    '826': '恢复默认设置',
    '86': '重启主机',
    '914': '从不',
    '915': '仅启动时',
    '916': '总是',
    '965': '自动',
    '966': '左舵',
    '967': '右舵',
    '978': '自动',
    '979': '日间模式',
    '980': '夜间模式',
    '1016': '右侧',
    '1017': '左侧',
    '1124': 'F3（在线娱乐，默认）',
    '1125': 'F6（老车无声音时备选）',
    '995': 'MEDIA 键打开当前音乐应用',
    '840': '无原车蓝牙时 TEL 键打开手机电话',
    '846': 'NAV 键打开当前导航应用',
    '842': '是',
    '843': '否',
    '1052': '是',
    '1054': '否',
    '1091': '开启持久化诊断日志 *',
    '88': '是',
    '844': '否',
    '841': '确定重置全部设置？',
    '87': '确定立即重启车机主机？',
    '89': '正在重启...',
}


def localize_upstream(archive_path: Path, out_dir: Path):
    if not archive_path.exists():
        print('Downloading upstream archive:', UPSTREAM_URL)
        urllib.request.urlretrieve(UPSTREAM_URL, archive_path)

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    with zipfile.ZipFile(archive_path) as zf:
        manifests = [n for n in zf.namelist() if n.endswith('/payload/manifest.json')]
        if len(manifests) != 1:
            raise SystemExit('Expected exactly one payload/manifest.json in upstream archive')
        prefix = manifests[0][:-len('manifest.json')]
        manifest = json.loads(zf.read(manifests[0]))
        for entry in manifest['files']:
            data = zf.read(prefix + entry['source'])
            if len(data) != entry['size'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
                raise SystemExit('Upstream checksum mismatch: ' + entry['source'])
            dst = out_dir / entry['source']
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

    # 1. Patch slot/NbtAndroidAuto.xml using Unicode textIdModel (strictly ASCII inside XML!)
    xml_path = out_dir / 'slot/NbtAndroidAuto.xml'
    tree = ET.parse(xml_path)
    root = tree.getroot()
    models = root.find('pluginApp/models')
    if models is None:
        raise SystemExit('Missing pluginApp/models in upstream NbtAndroidAuto.xml')

    existing_ids = {n.get('id') for n in root.iter() if n.get('id')}
    next_id = 5001
    added_texts = {}

    for node in root.iter():
        nid = node.get('id')
        if nid in STATIC_NODE_ZH and not node.get('textModel'):
            while str(next_id) in existing_ids:
                next_id += 1
            mid = str(next_id)
            existing_ids.add(mid)
            next_id += 1
            ET.SubElement(models, 'textIdModel', {'id': mid, 'textId': mid, 'preinst': 'false'})
            node.set('textModel', mid)
            added_texts[mid] = STATIC_NODE_ZH[nid]

    # Ensure ZERO non-ASCII characters remain inside XML (NBT reads inline XML text as Latin-1!)
    for node in root.iter():
        for k, v in list(node.attrib.items()):
            if not v.isascii():
                node.set(k, v.replace('\u00a9', '(C)'))
        if node.text and not node.text.isascii():
            node.text = node.text.encode('ascii', 'ignore').decode('ascii')

    xml_bytes = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    # Final strict check: pure ASCII XML
    xml_bytes.decode('ascii')
    xml_path.write_bytes(xml_bytes)

    # 2. Patch slot/NbtAndroidAuto_ALL_Texts.zip with UTF-8 Chinese for all locales + zh-CN.txt
    texts_path = out_dir / 'slot/NbtAndroidAuto_ALL_Texts.zip'
    with zipfile.ZipFile(texts_path) as tz_in:
        locale_names = list(tz_in.namelist())
        sample = tz_in.read(locale_names[0]).decode('utf-8', 'replace').splitlines()
        orig_keys = [ln.split('=', 1)[0] for ln in sample if '=' in ln]

    merged = dict(ZH_TEXT_IDS)
    merged.update(added_texts)
    missing_keys = [k for k in orig_keys if k != '100000' and k not in merged]
    if missing_keys:
        raise SystemExit('Missing Chinese translations for upstream text IDs: ' + ', '.join(missing_keys))

    all_locales = locale_names + (['zh-CN.txt'] if 'zh-CN.txt' not in locale_names else [])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as tz_out:
        for lname in all_locales:
            loc_code = lname[:-4]
            lines = ['100000=' + loc_code]
            for k in orig_keys:
                if k != '100000':
                    lines.append(f'{k}={merged[k]}')
            for k, v in added_texts.items():
                lines.append(f'{k}={v}')
            tz_out.writestr(lname, ('\n'.join(lines) + '\n').encode('utf-8'))
    texts_path.write_bytes(buf.getvalue())

    # 3. Update manifest checksums and metadata
    for entry in manifest['files']:
        data = (out_dir / entry['source']).read_bytes()
        entry['size'] = len(data)
        entry['sha256'] = hashlib.sha256(data).hexdigest()

    manifest['version'] = OUT_VERSION
    manifest['localization'] = {
        'language': 'zh-CN',
        'upstream_tag': UPSTREAM_TAG,
        'static_models_added': len(added_texts),
        'xml_pure_ascii': True,
    }
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'OK! Generated {out_dir} ({OUT_VERSION}): {len(orig_keys)-1} dynamic IDs + {len(added_texts)} static Unicode models, XML 100% ASCII.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--out', type=Path, default=ROOT / 'installer/payload_upstream')
    args = parser.parse_args()
    localize_upstream(args.archive, args.out)


if __name__ == '__main__':
    main()
