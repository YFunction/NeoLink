# 下一步路线

## 需求对照

| 目标 | 现状 | 差距 |
| --- | --- | --- |
| H.264 硬件解码 | ✅ MediaCodec 60 fps | — |
| 左右眼独立渲染 | ⚠️ 单个 SurfaceView 显示 2D 双目图 | 无每眼 viewport、无 GL、无畸变 |
| Pico SDK 畸变校正 | ❌ 驱动里手调近似多项式 | 未用官方参数/系统 SDK |
| 头部追踪回传 | ✅ 3DoF rotation vector | 无位置、无预测 |
| 手柄追踪回传 | ❌ | 未接 controller service |

## 方案 A：驱动侧接入官方畸变（改动最小，先做）

1. 把 `pc/driver.cpp` 的 `ComputeDistortion` 换成 `docs/svrapi_config.txt` 的多项式：

   ```
   scale = K0 + K2*r^2 + K4*r^4 + K6*r^6
   K0=0.684952714  K2=0.126853243  K4=0.14384007  K6=0.108183761
   ```

   关键未知：r 的归一化（r=1 在 corner 还是 half-width）、以及 `gLensInverse=false`
   时多项式是 panel→texture 还是 texture→panel。建议把 K 和归一化模式放进
   `out/lens.txt`，驱动启动时读取，避免每次改代码重编译。

2. 几何也要对齐真实面板，否则畸变对不上：
   - 每眼输出 viewport 1440×1600，总纹理 2880×1600；
   - `GetProjectionRaw` 用 101°×101°（tan(50.5°)=1.213）；
   - eye buffer 1440×1440（或按性能降到 720×720），不是现在的 864×960 / 90°×96°。

3. 判断标准：看 SteamVR 主页地面网格（`out/grab_live.png` 里那种深蓝网格），
   边缘直线应当在头显里保持直。用 `stream.py --pattern` 的方格图也可以。

## 方案 B：客户端 VR 模式（最终形态）

Neo 1 系统自带 Pico SDK 运行库：

```
/system/lib64/libpvrserviceclient.so   # Pico VR 服务客户端（提交眼纹理/拿姿态）
/system/lib64/libpvr.so
/system/lib64/libPvr_UnitySDK.so       # Unity 插件同款
```

思路：用 `libpvrserviceclient.so` 创建 VR 模式 surface，由系统做畸变、时间扭曲、
vsync；客户端只负责把 H.264 解到每眼 1440×1440 的 GL 纹理再提交。这样畸变、
色差、IPD 全部由官方标定保证，不再猜多项式。

要先做的事：

1. `adb pull /system/lib64/libpvrserviceclient.so`，导出动态符号表（aarch64 ELF），
   找 create/begin/submit/shutdown 一族接口。
2. 找 Pico SDK 1.x 的 `pvrserviceclient.h`（Neo 1 对应 C086 固件），确认结构体布局。
3. 用 NDK 写最小 demo：初始化 → 提交纯色眼纹理 → 确认头显能显示且畸变正确。

## 方案 C：接 ALVR

`neo1-alvr` 是 Neo 2 的 ALVR 20.14.1 客户端，协议层可复用，但渲染层用的是 Neo 2
的 Pico SDK 2.x。Neo 1 的固件是 C086/B228，SDK 版本不同。等方案 B 验证可行后，
再决定是移植 ALVR 协议还是继续自建 SteamVR 驱动。

## 传输

- USB 现在可用（14 Mbps 视频、~1.5 MB/s，USB 2.0 足够），但**摘下头显会掉线**，
  适合短时测试。
- Wi-Fi 作为稳定主路径：app 里加 `ServerSocket(9944)` 监听，PC 扫描局域网连接；
  adb 只用于安装/启动。改完后 USB 掉线也不影响串流。

## 手柄

系统包 `htc.com.vr.pico.controllerdevice` / `com.picovr.device.svr` 提供手柄服务。
需要在客户端通过 Pico SDK 的 controller API 或直接绑定服务，拿到左右手 pose 和按键，
再按 OpenVR 的按键映射回传。
