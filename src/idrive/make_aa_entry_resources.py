"""Build the local NbtAndroidAuto plugin package (XML, manifest, text/image zips). Never installs anything.
Usage: python make_aa_entry_resources.py <output-dir>   (libNbtAndroidAuto.so is built separately in the QNX VM)
Text ids 2..9 are the status lines (47..56: the menu of 2026-11-27; checkbox texts are in the XML) the plugin switches between (aa_entry_plugin.cpp kTxt*)."""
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
# This Chinese edition also fills the stock fallback locales used by Chinese NBT firmware.
CHINESE = {
    1: 'CarPlay / Android Auto',
    2: '请通过 USB 连接手机',
    3: '未连接手机',
    4: '正在启动…',
    5: ' ',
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
    47: '进入 CarPlay 或 Android Auto',
    48: '进入 CarPlay',
    49: '进入 Android Auto',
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
}
languages = ['de', 'en-UK', 'en-US', 'es-US', 'es-ES', 'fr-FR', 'fr-CA', 'it', 'pt', 'ru', 'zh-CN', 'zh-TW']
with zipfile.ZipFile(output / 'NbtAndroidAuto_ALL_Texts.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for language in languages:
        body = '100000=' + language + '\n' + ''.join('%d=%s\n' % (k, v) for k, v in sorted(CHINESE.items()))
        archive.writestr(language + '.txt', body.encode('utf-8'))
with zipfile.ZipFile(output / 'NbtAndroidAuto_ALL_Images.zip', 'w'):
    pass
print('Local package resources created:', output)
