"""Build the local NbtAndroidAuto plugin package (XML, manifest, text/image zips). Never installs anything.
Usage: python make_aa_entry_resources.py <output-dir>   (libNbtAndroidAuto.so is built separately in the QNX VM)
Text ids 2..9 are the status lines (50..56: the settings pages; checkbox texts are in the XML) the plugin switches between (aa_entry_plugin.cpp kTxt*)."""
from pathlib import Path
import shutil
import sys
import zipfile
import xml.etree.ElementTree as ET

source = Path(__file__).resolve().parent
output = Path(sys.argv[1]).resolve()
output.mkdir(parents=True, exist_ok=True)
for name in ('NbtAndroidAuto.xml', 'NbtAndroidAuto.manifest'):
    ET.parse(source / name)
    shutil.copyfile(source / name, output / name)
# keep every line short: the page shows about 25 characters per line (car 2026-11-08)
CHINESE = {
    1: 'CarPlay / Android Auto',
    2: '请通过 USB 连接手机',
    3: '未连接手机',
    4: '正在启动…',
    5: '设备已连接',
    6: '请重新连接手机',
    7: '不支持此设备',
    8: '服务未运行',
    9: '请仅连接手机',
    10: '画面模式',
    11: '分屏显示',
    12: '全屏显示',
    13: '提示：16:9 画面可配合分屏',
    14: '宽屏画面清晰度略低',
    15: '切换前请拔下手机',
    16: '分屏显示（已启用）',
    17: '全屏显示（已启用）',
    18: '已保存画面模式',
    19: '重启服务',
    20: '正在重启服务',
    21: '重启系统',
    22: '立即重启车机？',
    23: '立即重启',
    24: '正在重启…',
    25: '启动后请等待 30 秒',
    26: '正在重启，请稍候',
    27: '请重新打开此页面',
    28: '无法连接车辆网关',
    29: '车机拒绝重启',
    30: '车辆网关未响应',
    31: '开机启动：开启',
    32: '开机启动：关闭',
    33: '设置已保存',
    34: '开机启动',
    35: '启动时显示浮窗：开启',
    36: '启动时显示浮窗：关闭',
    37: '启动时显示信息浮窗',
    38: '解码方式：软件解码',
    39: '解码方式：硬件解码',
    40: '解码方式',
    41: '浮窗大小：全宽',
    42: '浮窗大小：小',
    43: '浮窗内容：行程',
    44: '浮窗内容：车辆',
    45: '信息浮窗',
    46: '请重启系统使设置生效',
    50: '设置',
    51: '高级设置',
    52: '恢复默认设置',
    53: '恢复所有设置为默认值？',
    54: '是',
    55: '否',
    56: '重启车机',
    57: 'CarPlay',
    58: 'Android Auto',
    59: '播放手机声音',
    60: '播放 CarPlay 声音',
    61: '播放 Android Auto 声音',
    62: 'CarPlay 设置',
    63: 'Android Auto 设置',
    64: 'NAV 键打开手机导航',
    65: 'NAV 键打开 CarPlay 导航',
    66: 'NAV 键打开 Android Auto 导航',
    67: '按 OPTION 键打开',
    68: 'CarPlay 设置',
    69: 'Android Auto 设置',
    79: 'CarPlay / Android Auto 设置',
    80: '自动连接',
    81: '长按返回键显示投屏',
    82: '显示信息浮窗',
    83: '全屏显示 *',
    84: '使用软件解码 *',
    85: '限制为 30 帧 *',
    86: '显示帧率',
    87: '显示音量变化',
    88: '使用大号信息浮窗',
    89: '切换信息浮窗位置',
    90: '优先使用圆角画面',
    91: '保持原车蓝牙连接 *',
    92: '关闭蓝牙时 TEL 键打开 CarPlay 电话',
    93: '优先显示电话收藏列表',
    94: '投屏内 BMW 图标触发收藏键 8',
    95: '断开后恢复原音源',
    96: '调试交互（隐藏投屏）',
}
# The status lines once more for the full-screen page (state 13, iDrive's TerminalUI type; user 2026-12-04): there an
# element of iDrive's covers the line's start, so these copies start with HOLD_PAD spaces. Ids HOLD_FIRST.. in the
# order of HOLD_STATUS; the plugin maps them the same way (aa_entry_plugin.cpp, kHoldPadFirst).
HOLD_PAD = 30   # 20 until 2026-12-04 (car: "Device connected" lost its "Devi")
HOLD_FIRST = 70
HOLD_STATUS = (2, 3, 4, 5, 6, 7, 8, 9, 46)
for texts in (CHINESE,):
    for i, base in enumerate(HOLD_STATUS):
        texts[HOLD_FIRST + i] = ' ' * HOLD_PAD + texts[base].strip() if texts[base].strip() else texts[base]
    # the two lines under the status, where the settings are (user 2026-12-04; aa_entry_plugin.cpp kTxtHint*): "Press
    # OPTION for" (67), then "CarPlay Settings." / Android Auto / both (68 / 69 / 79, by the phone); padded alike
    for i in (67, 68, 69, 79):
        texts[i] = ' ' * HOLD_PAD + texts[i]
languages = ['de', 'en-UK', 'en-US', 'es-US', 'es-ES', 'fr-FR', 'fr-CA', 'it', 'pt', 'ru', 'zh-CN', 'zh-TW']
with zipfile.ZipFile(output / 'NbtAndroidAuto_ALL_Texts.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for language in languages:
        texts = CHINESE
        body = '100000=' + language + '\n' + ''.join('%d=%s\n' % (k, v) for k, v in sorted(texts.items()))
        archive.writestr(language + '.txt', body.encode('utf-8'))
with zipfile.ZipFile(output / 'NbtAndroidAuto_ALL_Images.zip', 'w'):
    pass
print('Local package resources created:', output)
