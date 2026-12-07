# 项目代码阅读报告 (Readings) — v4.2

## 1. 项目概览
**项目名称**: HeartRater 心率助手（iQOO Watch GT 等标准蓝牙心率设备）
**功能**: 实时读取手表心率，显示在 Windows 悬浮窗 / 手机网页 / 直播间，并可同步到 Minecraft 计分板。
**核心技术**:
- **Python**: `customtkinter` (GUI), `bleak` (BLE/WinRT), `flask`+`werkzeug` (Web), `paho-mqtt` (云同步), `mcrcon` (MC RCON)。
- **Web**: Web Bluetooth API, MQTT over WebSockets, Wake Lock。

## 2. 文件详细分析

### 2.1 `hr.py`（桌面主程序）
- **BleWorker**: 单线程单 asyncio 事件循环，命令队列驱动的状态机（scan / connect / disconnect / quit）。连接失败按 2→4→8→15s 指数退避重连；通知回调解析 uint8/uint16 心率并写入共享状态。
- **HRControlApp**: 主面板。UI 主循环每 150ms 只排空事件队列，**内容不变不重绘**；启动可自动连接上次设备；连接按钮兼作断开。
- **HRWidget**: 纯数字透明悬浮窗，拖动/滚轮缩放/右键隐藏，位置与字号持久化。
- **WebManager**: werkzeug `make_server` 双栈（`::` + `0.0.0.0`），开关真正 shutdown；`/api/hr` 返回 `{hr, connected, ts, device}`，超过 6s 无数据 hr 归 0。
- **MqttSync**: paho 2.x，`connect_async` + 自动重连，心率通知即发布，断连发布 0。
- **配置**: `hr_config.json`（exe 同目录）保存字号/颜色/位置/开关/频道/上次设备。

### 2.2 `HR-Sync-2-mc.py`（MC 同步网关）
- 配置外置 `mc_sync_config.json`（首次运行生成，gitignore）。
- **RconLink**: 持久 RCON 连接，断线重连；心率去重（变化才发，60s 重发保活）。
- 数据源：HTTP 轮询（requests.Session）+ MQTT 订阅（paho 2.x），自动创建 `heart_rate` 计分项。

### 2.3 Web 组件
- **`sender.html`**: Web Bluetooth 连接手表；GATT 断线指数退避自动重连（无需刷新）；Wake Lock 保持屏幕常亮；支持 `?topic=`、私有频道生成、复制观看链接、搜索所有设备兜底。
- **`index.html`**: MQTT 订阅观看端；按实际 BPM 驱动心跳动画；6s 无数据自动离线；`?topic=` 参数；纯黑背景便于 OBS 滤色。
- **`pulsoid.html`**: Pulsoid Widget 嵌入，`?id=` / `?url=` 可覆盖默认 Widget。

### 2.4 其他
- `README.md` 简明使用指南；`docs/advanced.md` 进阶（配置/编译/架构）。
- `HeartRateMonitor_v4.2.spec` / `v4.2编译.bat`: PyInstaller 打包。
- `requirements.txt` / `LICENSE`(MIT) / `mc_sync_config.example.json`。

## 3. 架构图解
```mermaid
graph TD
    Watch[手表/心率带] -->|BLE| PC_App[hr.py 桌面版]
    Watch -->|Web Bluetooth| Mobile[sender.html 安卓]

    PC_App -->|显示| HUD[桌面悬浮窗]
    PC_App -->|HTTP :8088 双栈| LAN[内网/IPv6 观看]
    PC_App -->|MQTT 发布| Broker[broker.emqx.io]
    Mobile -->|MQTT 发布| Broker

    Broker -->|订阅| Viewer[index.html 观看端]
    Broker -->|订阅| MC[HR-Sync-2-mc.py]
    LAN -->|HTTP 轮询| MC
    MC -->|RCON 长连接| Server[Minecraft 计分板]
```