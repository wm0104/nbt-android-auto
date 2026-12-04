# NBT CarPlay / Android Auto 中文安装器

为宝马第一代 NBT（QNX）安装 CarPlay 和 Android Auto。安装后可从「互联驾驶 → CarPlay / Android Auto」进入。
安装器界面、操作提示和本项目的车机菜单使用简体中文。安装需要车机的 SSH 地址和 root 密码，密码不会保存到电脑。

## 准备 SSH 访问

原厂 NBT 需要先开启 SSH 登录。可以使用 FeatureInstaller，或按照项目的调试串口说明自行开启。
FeatureInstaller 有时需要尝试多次，最后一步报错时也可以先测试 SSH 是否已能连接。

```sh
ssh root@169.254.199.99
```

[调试串口说明](../docs/SSH-ACCESS-SERIAL.md)

root 密码可参考项目原文引用的论坛帖子。开启 SSH 会修改车机配置，请自行承担修改风险。
[SSH 访问指南](https://www.supramkv.com/threads/ssh-access-guide-supra-nbtevo-headunit.24190/)

## 安装与使用

1. 用 ENET 网线连接电脑和车辆，打开点火开关。NBT 的常见 IP 地址是 `169.254.199.99`。
2. Windows 上运行 `NBT-AndroidAuto-Installer.exe`。macOS 上运行 `NBT-AndroidAuto-Installer.app`，首次启动可右键选择「打开」。
3. 输入车机 IP 地址和 root 密码，点击「安装 / 更新」。
4. 「车辆网关」用于车机菜单中的「重启车机」。留空时，安装器自动搜索网关，或继续使用已保存的地址。点击「搜索」可以自动填写，手动输入的地址会替换已保存的地址。
5. 如果提示未找到网关，可用 ISTA 或 E-Sys 查看网关 IP，填入后重新安装。
6. 长按音量电源键约 30 秒重启 iDrive。
7. 插入手机，打开「互联驾驶 → CarPlay / Android Auto」。

更新时使用新版安装器再次安装，原有设置会保留。点击「卸载」可移除安装的两个目录，卸载后请重启车机。
点击「保存诊断日志」可下载 ZIP 日志，供故障排查使用。

主页面显示手机连接状态，按旋钮旁的 OPTION 键打开设置。

## 车机菜单对照

| 中文菜单 | 用途 |
|---|---|
| 自动连接 | 手机连接后自动启动投屏 |
| 播放 CarPlay 声音 / 播放 Android Auto 声音 | 切换到手机音源并请求播放 |
| 长按返回键显示投屏 | 长按旋钮旁的 BACK 键调出手机画面 |
| 显示信息浮窗 | 在手机画面上显示行程和车辆信息 |
| 全屏显示 * | 使用全屏画面 |
| 使用软件解码 * | 切换为 CPU 视频解码 |
| 限制为 30 帧 * | 将视频帧率限制为 30 帧每秒 |
| 显示帧率 | 显示实际画面帧率 |
| 显示音量变化 | 调音量时显示提示 |
| 使用大号信息浮窗 | 扩大行程与车辆信息浮窗 |
| 断开后恢复原音源 | 结束手机连接后切回之前的音源 |
| 调试交互（隐藏投屏） | 临时隐藏手机画面以检查原车界面 |
| 切换信息浮窗位置 | 在两种信息浮窗位置间切换 |
| 优先使用圆角画面 | 下次连接时优先采用圆角画面 |
| 保持原车蓝牙连接 * | 使用原车蓝牙连接模式 |
| 关闭蓝牙时 TEL 键打开 CarPlay 电话 | 使用 CarPlay 通话模式时，TEL 键打开手机电话应用 |
| 优先显示电话收藏列表 | 方向盘电话键优先打开收藏列表 |
| NAV 键打开手机导航 | 使用 NAV 键调出手机导航应用 |
| 投屏内 BMW 图标触发收藏键 8 | 在手机投屏里选择 BMW 图标时调用原车收藏键 8 |
| 恢复默认设置 | 将插件设置恢复为默认值 |

带 `*` 的选项在重启车机后生效。

## 写入车机的内容

| 目录 | 内容 |
|---|---|
| `/var/opt/hmi/data/rw/NbtAndroidAutoRT/` | 服务程序、证书、启动与重启脚本、设置、CarPlay 配对信息、日志和诊断快照 |
| `/var/opt/hmi/data/rw/Plugins/NbtAndroidAuto/` | iDrive 菜单插件和界面资源 |

每个文件先写入 `.tmp` 临时文件，再回读逐字节校验，成功后才替换目标文件。
运行时，`boot.sh` 在内存中把 CarPlay 通话库链接为免提引擎的 `/opt/speech/lib/liba2i_client.so`，
服务也会在 `/fs/ram3` 和 `/dev/shmem` 保存运行状态。重启后会清除这些内存状态。
卸载后需要重启，免提引擎才会释放已加载的通话库。未进行 CarPlay 通话时，该库传递原车音频。

## 使用 Python 版本

需要 Python 3.8 或更新版本。安装 `paramiko` 3.x，4.x 已移除 NBT 所需的旧版 `ssh-rsa` 支持。
`payload/` 文件夹应放在安装脚本旁边。

```sh
pip3 install "paramiko>=3.4,<4"
python3 nbt_aa_installer.py
```

命令行安装与重启可使用以下命令。`--gateway <ip>` 可以手动指定车辆网关。

```sh
python3 nbt_aa_installer.py --cli install
python3 nbt_aa_installer.py --cli reboot
```

## 开发与打包

- `python installer/make_payload.py [version]` 将构建结果收集到 `installer/payload/`，并生成每个文件的 SHA-256 清单。
- `installer/build_windows.ps1` 生成 Windows 安装器，`installer/build_mac.sh` 在 Mac 上生成应用。
- QNX 虚拟机测试可使用隐藏选项 `--key <ssh-key>` 和 `--root <测试目录>`。
