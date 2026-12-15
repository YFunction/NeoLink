# 初代 Pico Neo USB 与 Wi-Fi 串流

## Neo Link 0.6.2 便携版

电脑端 0.6.2 修正进入游戏时视角过低的问题。请先退出 SteamVR 和 Neo Link，再覆盖解压，保留 data/out。头显端仍为 0.6.1，无需重装或重新配对。眼高指眼睛到虚拟地面的距离，默认 165 cm，可在串流时调整到 100–220 cm，自动保存。复位恢复默认眼高。长按扳机两秒仍用于归中。

完整解压构建生成的 NeoLink-0.6.2-Windows-x64.zip，双击 NeoLink.exe。请保留旁边的 data 文件夹。详见 [中文说明](desktop/使用说明.txt)。下文中的 Start.cmd 仅供源码开发环境使用。

升级时关闭旧程序，将电脑端压缩包覆盖解压至原目录，保留 data/out。插线点“USB 更新”，无需重新配对。0.6.1 起支持无线查看头显版本。

无线模式首次请用 USB 配对。两台设备连同一局域网，勾选“无线串流”，点击“USB 配对”后测试画面。出现 FPS 后即可拔线。之后先在头显打开 Neo Link，再从电脑启动。校园网若隔离客户端，可让头显连接 Windows 移动热点。地址改变后会通过 UDP 48472 自动查找已配对的 0.6.0 头显并验证 TLS 证书。网络禁用广播时可点“输入 IP”。网络隔离时需先切换到可互通的网络。

无线模式通过 USB 读取证书指纹和设备密钥，保存在 data/out/wifi.json，请勿分享。配对后电脑主动连接头显 TCP 48471，分别传输视频、姿态和手柄数据，使用 TLS 1.2。无需开启网络 ADB。开发环境可运行 python link.py wifi-install 配对，然后运行 python link.py wifi-check、wifi-test、wifi-live 或 wifi-vrchat。停止时向标准输入写入 stop。

构建顺序为 build.ps1、desktop/build.ps1、desktop/package.ps1。打包使用 out/python-embed.zip（官方 Python 3.12.10 嵌入版 x64）、本机 ADB 和 FFmpeg。打包脚本使用独立的空白暂存目录，排除用户标定、日志与签名密钥。

适用于本机（RTX 5070 Laptop）和已授权的 A7110（Pico Neo 1，Android 7.1.2，2880×1600）。
双击 Start.cmd，选 1、2、3 或 5。每次会先检查设备，然后更新独立调试应用 local.neo1.usb。
电脑端不需要 PICO Connect。

## 菜单

1. 离线显示测试。画面为深蓝网格和中央绿框，左眼青色短线，右眼橙色短线。
2. 通过 ADB 发送 30 秒测试图（固定图案，不跟随姿态）。
3. 先退出已有 SteamVR，再面向正前方启动。程序使用 out/test.vrpath 的独立配置。
   SteamVR 就绪后启动支持 OpenVR 的坐姿游戏。按 Ctrl+C 结束发送并退出 SteamVR。
   双击 Recenter.cmd 重设初始方向。
4. 结束头显上的测试应用。
5. 启动带 VRChat 按键映射的 SteamVR 串流。游戏另行打开，详见 [VRChat 操作表](docs/vrchat.md)。

额外模式（直接调用）：

    python -u stream.py --test 30                  # 测试图
    python -u stream.py --pattern out/calib.png 60 # 非对称标定图（验证方向/眼别）
    python -u stream.py --launch                   # SteamVR 实时串流
    python -u stream.py --launch --noflip          # 关闭 180° 旋转（仅调试）

## 手柄更新（2026-12-13）

菜单 3 默认启用手柄。双手水平前指并面向正前方，长按任一扳机两秒后松开，视角和已连接手柄一起校准。以左手实测修正旋转方向，右手沿用同一映射。默认通过前臂模型估算握点，不支持真实平移。详见 [手柄调试](docs/controller_debug.md)。

## 已验证（2026-12-12）

- USB 测试图：解码稳定 60 fps，`sensor 15`，转头时四元数变化。
- SteamVR 实时链路：隔离配置激活 neo1usb 驱动，合成器持续 present（60/s），
  镜像采集非黑，头显端解码显示 52–57 fps。
- 180° 面板旋转：非对称标定图确认。修正前原图左上红块显示在右下、左眼看到 R；
  加 `-vf hflip,vflip` 后红块回左上、左眼看到 L。
- 姿态回传：Android rotation vector → 共享内存 → 驱动 `DriverPose_t`，画面随头转动。

## 关键实现

- 屏幕：`ro.pvr.hmd.type=JDI35x2`，左右各一块 1440×1600 JDI 屏，Android 暴露为
  2880×1600。整幅画面在送显前需旋转 180°（左右眼也随之交换，正是面板倒装的结果）。
- 镜像：`GetMirrorTextureD3D11` 返回 **1296×1440/眼**（1.5× 超采样）。mirror.exe
  用双缓冲 staging 纹理、双眼合并一次 Map、预计算缩放表，采集约 98 fps。
- 发送：`feed()` 用固定 60 Hz 截止时间调度，避免“发送耗时之外再等 16 ms”。
- 编码：libx264 ultrafast/zerolatency，14 Mbps，AUD 分包；编码能力约 180 fps，不是瓶颈。
- 传输：`adb forward tcp:0 localabstract:neo1usb.v1`，长度前缀 + Annex-B 访问单元。
- 解码：MediaCodec → SurfaceView 全屏（2D 模式，暂未做每眼 viewport 与 GL 畸变）。

## 已知问题

- **摘下头显会掉 USB**：设备休眠时 USB 会被挂起，`adb devices` 里设备消失。
  测试时保持佩戴；掉线后重新插拔，必要时长按电源键重启头显。
- **USB 调试授权**：重启后若 `adb devices` 显示 offline 或 shell 卡住，戴上头显确认
  “允许 USB 调试”，或撤销授权后重插。
- **镜头畸变仍是近似值**：驱动里 `k=0.89+0.60r²` 是手调近似，未接官方参数，
  边缘直线可能仍会弯。
- 头显使用 3DoF 姿态。头部位置、音频、边界、异步重投影和完整镜片标定尚未接入。
- 镜像是未校正的双目图，每眼缩放到 864×960，软件编码 H.264。仅坐姿短时检查，
  方向不符或不适立即摘下。

## 官方标定资料（新发现）

`/vendor/etc/qvr/svrapi_config.txt`（已存 `docs/svrapi_config.txt`）是明文，含本机参数：

| 参数 | 值 |
| --- | --- |
| 每眼 eye buffer | 1440×1440 |
| eye buffer FOV | 101° × 101° |
| 面板（每眼） | 1440×1600 |
| 镜头畸变多项式 | K0=0.684952714, K2=0.126853243, K4=0.14384007, K6=0.108183761（K1/K3/K5=0） |
| gLensInverse | false |
| 色差校正 | R=0.99, G=1.0, B=1.015 |
| warp mesh | 64×64，gMeshDiscardUV=2.8 |
| IMU 相对头中心偏移 | (-0.02, -0.02625, 0.066175) m |

`/system/etc/pvr/psmvrapi_config*.txt` 是加密的 Pico 标定，读不出明文。

设备自带 Pico SDK 运行库（建议后续直接复用，而不是自己拟合畸变）：

```
/system/lib64/libpvrserviceclient.so
/system/lib64/libpvr.so
/system/lib64/libPvr_UnitySDK.so
/system/lib64/libpvrmodule_platform.so
```

## 构建

从源码构建前，请自行准备有权使用的 Pico SDK，将控制器依赖放到 `app/libs/pvr_classes.jar`。Android SDK 从 ANDROID_HOME 或本机默认目录读取。请按本机安装位置核对脚本里的 JDK、SteamVR 和 FFmpeg 路径。首次构建会生成本地调试签名。不同签名的 APK 无法直接覆盖安装。


`build.ps1` 使用本机 Android SDK、JDK 21 和 MinGW 重新构建。PC 部分构建前必须先退出
SteamVR（`driver_neo1usb.dll` 被 vrserver 占用会构建失败）。保留 `out/assets/sample.bin`、
`out/local.jks` 和 `out/test.vrpath`。后者使用本机绝对路径。`local.jks` 仅用于本地调试，
请勿分发。SteamVR 头文件许可证见 `pc/LICENSE.openvr`。

## 辅助脚本

- `make_calib.py`：生成 1728×960 非对称标定图（四角红绿蓝黄 + TOP/BOTTOM + L/R）。
- `grab.py`：从共享内存抓一帧存 PNG，便于不开头显检查画面。
- `capture_raw.py`：抓 N 帧原始 BGRA，用于离线压测编码器/采集吞吐。

## 可选手柄视觉定位

桌面版运行 Camera.cmd，配合 [双手定位卡](docs/markers.html) 和 [定位说明](docs/定位说明.txt) 获取相对 XYZ。按 Esc 停止，普通串流无需摄像头。旋转仍来自 Pico。首次识别或长按扳机两秒时将当前标记位置设为中立点。仅支持正面可见的标记，单目深度是估计值。

打包前准备 Windows x64 Python 3.12 依赖，可使用 pip install --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --target out/visionlocal numpy==2.2.6 opencv-python==4.12.0.88 。当前本机验证版本为 NumPy 2.5.1 和 OpenCV 4.10.0.84。运行 python -m unittest test_optical 检查位移、遮挡和再校准，图像测试需要可导入 cv2 与 numpy。

### 接收端发布与升级

每次改动接收端都要递增 app/AndroidManifest.xml 的 versionCode，并更新 versionName。使用原签名密钥构建，妥善保管离线备份，不要发布密钥。运行 build.ps1 -AppOnly 生成 APK 和 receiver.json，然后运行 desktop/build.ps1 和 desktop/package.ps1。后者检查已发布证书的 SHA-256 指纹、包名和版本。其他开发者采用独立签名发行时，应为自己的发布渠道设置证书指纹，无法直接覆盖原渠道安装。仅发布生成的干净压缩包，勿打包个人使用目录。

电脑端从 receiver.json 读取实际 APK 版本与摘要。命令行 link.py update 或 link.py wifi-update 仅通过 USB 覆盖安装，后者在升级已配对头显后尝试重新打开无线接收端。更新不执行卸载或重新配对。无线检测只返回版本，不能静默安装。
