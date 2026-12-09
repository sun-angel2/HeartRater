# 代码导读 — v4.4

**简体中文** · [English](Readings.en.md) · [日本語](Readings.ja.md)

## 1. 项目概览

**项目名称**：HeartRater（手表心率读取与分享工具）

**功能**：通过蓝牙读取手表或心率带的实时心率，显示在 Windows 悬浮窗、手机网页和直播间，并可同步到 Minecraft 计分板。

**技术栈**：

- 桌面端：`customtkinter`（界面）、`bleak`（BLE / WinRT）、`flask` + `werkzeug`（Web 服务）、`paho-mqtt`（云同步）、`pillow`（悬浮窗绘制与图标）。
- 网页端：Web Bluetooth API、MQTT over WebSocket、Wake Lock。
- MC 网关：`requests`、`paho-mqtt`、`mcrcon`。

## 2. 桌面主程序 `hr.py`

`hr.py` 由四个互不阻塞的部分组成，它们之间只通过少量共享数据传递信息。

| 部分 | 运行位置 | 职责 |
| :-- | :-- | :-- |
| `HRControlApp` | Tk 主线程 | 界面、按钮响应、每 150ms 刷新一次显示 |
| `BleWorker` | 独立线程 + 独立 asyncio 事件循环 | 扫描、连接、订阅心率通知、断线重连 |
| `WebManager` / `MqttSync` | 各自的后台线程 | 对外提供 `/api/hr`，向 MQTT 频道发布心率 |
| `HRWidget` | Tk 主线程 | 透明悬浮窗 |

### 2.1 共享状态

```python
STATE = {"hr": 0, "ts": 0.0, "connected": False, "name": ""}
LOCK = threading.RLock()
HISTORY = deque(maxlen=60)     # 趋势图数据
EVENT_Q = queue.Queue()         # 后台线程 -> 界面线程
```

- 所有对 `STATE` 的读取都经过 `snapshot()`，它在锁内复制一份完整的字典再返回。调用方拿到副本后不再持有锁，因此不会出现锁嵌套。
- `live_hr()` 判断数据是否新鲜：已连接且距上次收到心率不超过 6 秒才返回数字，否则返回 0。Web 接口、界面和 MC 网关都依赖这个规则，离线后不会一直显示旧数字。
- 后台线程不直接操作界面，而是向 `EVENT_Q` 放入事件（`phase`、`hr`、`scan_done`、`error`），由界面线程在 `_ui_tick` 中取出处理。

### 2.2 蓝牙部分 `BleWorker`

- 整个 BLE 工作运行在一个独立线程的事件循环里，通过命令队列接收 `scan`、`connect`、`disconnect`、`quit` 四种命令。
- 扫描使用 `BleakScanner.discover(return_adv=True)`，优先按广播中的心率服务 UUID 过滤，设备名包含 iQOO、Watch、Band 等关键词的作为补充。
- 连接成功后订阅 `0x2A37` 特征。回调按首字节 bit0 判断心率是 uint8 还是 uint16。
- 连接断开后进入重连循环，间隔按 2、4、8、15 秒递增，上限 15 秒。用户主动断开或软件退出时跳出循环。
- 蓝牙异常经过 `friendly_error()` 转换成中文提示，例如配对、蓝牙关闭、手表未开放心率服务等。

### 2.3 界面 `HRControlApp`

- 界面用 `grid` / `pack` 混合布局，分为顶栏、状态卡、设备区和三个标签页（悬浮窗、远程分享、关于）。所有控件显式指定颜色，不依赖 customtkinter 的主题文件。
- `_ui_tick` 每 150ms 执行一次，只排空事件队列并对比状态是否变化。数字、状态文字、悬浮窗内容都做了缓存，内容不变时不会触发重绘。
- 连接状态有五种：`idle`、`scanning`、`connecting`、`connected`、`reconnecting`。其中 `connected` 状态下又分"有数据"和"等待心率数据"两种显示，避免手表没在测心率时被误判为断线。
- 连接按钮同时承担断开功能：已连接或连接中时点击即断开。
- 主窗口用 `grid` 布局，只有状态卡一行带伸缩权重，所以窗口拉大或缩小时，多出来或缺少的高度都由折线图承担，其余部分保持不变。
- `_fit_window()` 在启动时执行一次：依次切换三个标签页量出各自需要的高度，取最大值作为标签页区域的高度，再关闭该区域的尺寸传递。因此切换标签页时窗口大小不变。它同时设置窗口的最小尺寸，并把窗口恢复到上次的大小和位置。

### 2.4 悬浮窗 `HRWidget`

- 使用 `overrideredirect` 和 `-transparentcolor` 实现透明背景，色键为 `#000001`。
- 数字由 Pillow 以灰度抗锯齿方式绘制成图片，再合成到色键背景上。这样可以避免系统字体在透明色键上产生彩色毛边。
- 字号按 `tk scaling` 换算成像素，因此在不同的系统缩放比例下大小一致。
- 鼠标穿透通过给窗口加上 `WS_EX_TRANSPARENT` 扩展样式实现。
- 拖动结束后把坐标写入配置，滚轮调整字号范围为 30 到 150。

### 2.5 Web 服务与 MQTT

- `WebManager` 分别在 `::` 和 `0.0.0.0` 上各启动一个 `werkzeug` 服务，关闭时逐个 `shutdown`，端口会立即释放。
- `/api/hr` 返回 `{hr, connected, ts, device}`。访问根路径会返回一个自带心跳动画的观看页面。
- `MqttSync` 使用 paho 2.x 的 `connect_async`，由库负责自动重连。只有收到连接确认后才发布消息，断开时发布一次 `hr=0`。

### 2.6 稳定性措施

- **崩溃日志**：接管 `sys.excepthook`、`threading.excepthook` 和 `Tk.report_callback_exception`，异常写入 exe 同目录的 `hr_error.log`。
- **单实例**：启动时创建命名互斥量 `HeartRater.Desktop.SingleInstance`，已存在时提示并退出。
- **退出流程**：先保存配置，再停止 BLE、MQTT、Web 服务，最后调用 `os._exit(0)`，跳过 WinRT 后台线程在解释器退出阶段的清理。
- **任务栏图标**：通过 `SetCurrentProcessExplicitAppUserModelID` 让任务栏使用 exe 内嵌的图标。

## 3. 其他文件

### 3.1 `HR-Sync-2-mc.py`（MC 同步网关）

- 配置保存在 `mc_sync_config.json`，首次运行自动生成。
- `RconLink` 维持 RCON 长连接，断线后自动重连。心率没有变化时不发送指令，每 60 秒重发一次。
- 数据源支持 HTTP 轮询和 MQTT 订阅，启动时自动创建 `heart_rate` 计分项。

### 3.2 网页端

- `sender.html`：用 Web Bluetooth 连接手表，支持断线自动重连、屏幕常亮、私有频道和 `?topic=` 参数。
- `index.html`：订阅 MQTT 频道的观看页，按实际心率驱动心跳动画，6 秒无数据自动离线，纯黑背景便于 OBS 滤色。
- `pulsoid.html`：嵌入 Pulsoid Widget，支持 `?id=` 和 `?url=` 覆盖。

### 3.3 资源与打包

- `assets/app.ico`：16 到 256 像素的多尺寸图标，用于 exe 文件图标和窗口图标。
- `assets/icon.png`：512 像素透明底图标，用于界面内展示和 README。
- `HeartRateMonitor_v4.4.spec`：PyInstaller 配置，收集 customtkinter 和 bleak 的全部资源，并打包 `assets/` 目录。
- `v4.4编译.bat`：一行命令完成打包。

## 4. 架构图

```mermaid
graph TD
    Watch[手表 / 心率带] -->|BLE| PC[hr.py 桌面版]
    Watch -->|Web Bluetooth| Sender[sender.html 安卓手机]

    PC --> HUD[桌面悬浮窗]
    PC -->|HTTP :8088 双栈| LAN[内网 / IPv6 网页观看]
    PC -->|MQTT 发布| Broker[broker.emqx.io]
    Sender -->|MQTT 发布| Broker

    Broker -->|MQTT 订阅| Viewer[index.html 观看端]
    Broker -->|MQTT 订阅| MC[HR-Sync-2-mc.py 网关]
    LAN -->|HTTP 轮询| MC
    MC -->|RCON 长连接| Server[Minecraft 计分板]
```

## 5. BLE 协议

标准心率服务为 `0x180D`，心率特征为 `0x2A37`。特征值的首字节是标志位，bit0 为 1 时心率占用两个字节（小端 uint16），否则占用一个字节（uint8）。
