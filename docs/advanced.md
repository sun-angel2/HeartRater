# 进阶文档 — v4.4

**简体中文** · [English](advanced.en.md) · [日本語](advanced.ja.md)

面向想改配置、自己编译或接服务器的用户。基础用法看 [README](../README.md)。

## 架构

```mermaid
graph TD
    Watch[手表 / 心率带] -->|BLE| PC[hr.py 桌面版]
    Watch -->|Web Bluetooth| Sender[sender.html 安卓手机]

    PC --> HUD[桌面悬浮窗]
    PC -->|HTTP :8088 IPv4+IPv6| LAN[内网 / IPv6 网页观看]
    PC -->|MQTT 发布| Broker[broker.emqx.io]
    Sender -->|MQTT 发布| Broker

    Broker -->|MQTT 订阅| Viewer[index.html 观看端]
    Broker -->|MQTT 订阅| MC[HR-Sync-2-mc.py 网关]
    LAN -->|HTTP 轮询| MC
    MC -->|RCON 长连接| Server[Minecraft 服务器计分板]
```

- 桌面版与网页发送端走同一条 MQTT 链路，观看端不关心数据来自哪边。
- 所有链路断线自动重连；超过 6 秒无数据即显示离线。

## 桌面版配置 `hr_config.json`

与 exe 同目录，自动生成，改前请先退出软件。

| 键 | 默认 | 说明 |
| :-- | :-- | :-- |
| `size` | 60 | HUD 字号（30–150，滚轮可调） |
| `color` | `""` | 固定颜色 `#RRGGBB`，留空按区间变色 |
| `hud_visible` / `hud_x` / `hud_y` | true / 自动 | 悬浮窗显隐与位置记忆 |
| `click_through` | false | 悬浮窗鼠标穿透（开启后不响应任何鼠标操作） |
| `win_w` / `win_h` / `win_x` / `win_y` | 自动 | 窗口大小和位置，退出时保存 |
| `win_max` | false | 上次退出时窗口是否处于最大化状态 |
| `web` | false | 启动时自动开 Web 服务（端口 8088） |
| `mqtt` | false | 启动时自动开 MQTT 云同步 |
| `topic` | `iqoo_watch_share/hr_data` | MQTT 频道，建议改成私有频道 |
| `last_address` / `last_name` / `autoconnect` | — / — / true | 启动自动连接上次设备 |

## HTTP 接口

`GET /api/hr` → `{"hr": 78, "connected": true, "ts": 1765000000.0, "device": "iQOO Watch GT"}`

- `hr` 为 0 表示离线或超过 6 秒未收到数据（旧数据不会一直挂着）。
- Web 服务同时绑定 IPv4 `0.0.0.0` 与 IPv6 `::`，开关关闭时真正停止监听。

## 崩溃日志 `hr_error.log`

与 exe 同目录，只在软件出错时写入，内容是时间、出错位置（主线程 / 后台线程 / 界面回调）和完整的堆栈。正常运行时不会生成这个文件。反馈问题时把它附在 Issue 里即可。

软件退出后如果 `hr_error.log` 里有内容，说明运行期间出现过错误，即使界面当时没有提示。

## MQTT 私有频道

默认频道 `iqoo_watch_share/hr_data` 是公开的，任何人都能订阅。建议：

1. 桌面版在「MQTT 云同步」下方改频道名（如 `heartrater/随便一串字母`），点应用；网页发送端点「生成私有频道」。
2. 用「复制网页观看链接」分享，链接自带 `?topic=` 参数，对方打开即看。
3. 观看端 / 发送端都支持 `?topic=xxx` URL 参数，发送端还会记住上次频道。

Broker 为公共 `broker.emqx.io:1883`（网页走 WSS 8084），如需自建改 `hr.py` 顶部常量。

## MC 网关配置 `mc_sync_config.json`

首次运行 `HR-Sync-2-mc.py` 自动生成（参考 `mc_sync_config.example.json`），已被 gitignore。

```json
{
  "rcon": { "host": "127.0.0.1", "port": 25575, "password": "你的RCON密码" },
  "mqtt": { "broker": "broker.emqx.io", "port": 1883 },
  "poll_interval": 1,
  "auto_setup_objective": true,
  "players": {
    "你的游戏ID": { "type": "http", "source": "http://[IPv6地址]:8088/api/hr" },
    "朋友游戏ID": { "type": "mqtt", "topic": "heartrater/你的私有频道" }
  }
}
```

- RCON 为长连接，断线自动重连；心率不变不发指令（每 60 秒重发一次防服务器重启丢分）。
- `auto_setup_objective` 会自动创建 `heart_rate` 计分项；侧边栏显示需自行执行
  `scoreboard objectives setdisplay sidebar heart_rate`。
- IPv6 地址会变，长期使用建议给电脑配 DDNS 域名，或干脆走 MQTT 数据源。

## 编译打包（Windows）

```bash
pip install -r requirements.txt pyinstaller
pyinstaller HeartRateMonitor_v4.4.spec
# 产物在 dist/HeartRateMonitor_v4.4.exe
```

或直接双击 `v4.4编译.bat`。BLE 依赖 bleak 的 WinRT 后端，打包钩子会自动收集。图标来自 `assets/app.ico`，同时作为 exe 文件图标和窗口图标；`assets/` 目录会一并打包进 exe。

## 目录结构

```
hr.py                     桌面版主程序（GUI + BLE + Web + MQTT）
HR-Sync-2-mc.py           MC 计分板同步网关
index.html                网页观看端（MQTT 订阅）
sender.html               网页发送端（Web Bluetooth + MQTT 发布）
pulsoid.html              Pulsoid Widget 嵌入页（?id= / ?url= 可覆盖）
assets/                   图标（app.ico 多尺寸，icon.png 512px）
docs/                     进阶文档、界面截图与演示 GIF
HeartRateMonitor_v4.4.spec / v4.4编译.bat   打包配置
mc_sync_config.example.json  MC 网关配置模板
requirements.txt          Python 依赖
Readings.md               代码导读
```

## BLE 协议

标准心率服务 `0x180D` / 特征 `0x2A37`：首字节 bit0 决定心率是 uint8 还是 uint16（小端）。
扫描按广播中的心率服务 UUID 过滤，名称关键词（iQOO/Watch/Band 等）作为兜底。