# ❤️ HeartRater — 把手表心率放上屏幕

![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Android%20%7C%20Web-blue)
![Python](https://img.shields.io/badge/Python-3.10%2B-green)
![Release](https://img.shields.io/badge/Release-v4.2-success)
![License](https://img.shields.io/badge/License-MIT-yellow)

用蓝牙读取手表（iQOO Watch GT 等标准心率设备）的实时心率，显示在 **电脑悬浮窗、手机网页、直播间**，还能同步进 **Minecraft 计分板**。断线自动重连，全程不用管。

## 它能帮你解决什么

- 🎮 **打游戏 / 直播时想看心率**：不用低头看表，屏幕角落一个悬浮数字，颜色随强度变化。
- 📱 **朋友想远程看你的心率**：发一个网页链接就行，对方不用装任何东西。
- ⛏️ **MC 服务器整活**：把玩家心率实时写进计分板，谁紧张一目了然。

## 三种用法，选一种就行

| 场景 | 用什么 | 入口 |
| :-- | :-- | :-- |
| 电脑前打游戏 / 直播 | Windows 桌面版 | [Releases 下载 exe](https://github.com/sun-angel2/HeartRater/releases) |
| 只有手机，想分享给朋友 | 网页版（免安装） | [发送端](https://sun-angel2.github.io/HeartRater/sender.html) / [观看端](https://sun-angel2.github.io/HeartRater/) |
| Minecraft 服务器 | 同步网关脚本 | [HR-Sync-2-mc.py](HR-Sync-2-mc.py) |

---

### 用法 1：Windows 桌面版（3 步）

1. 从 [Releases](https://github.com/sun-angel2/HeartRater/releases) 下载 `HeartRateMonitor_v4.2.exe`，双击打开。
2. 手表点亮并停在心率界面 → 点 **扫描设备** → 选中手表 → **连接**。下次启动会自动连上次的手表。
3. 完事。悬浮窗可以 **拖动移动、滚轮缩放、右键隐藏**；想远程分享就打开下面的开关：
   - **Web 服务**：生成内网 / IPv6 链接，手机浏览器直接看（防火墙放行 8088 端口）。
   - **MQTT 云同步**：点「复制网页观看链接」发给朋友，任何网络都能看。

> 首次运行防火墙弹窗请勾选 ✅专用网络 和 ✅公用网络。

### 用法 2：网页版（3 步，免安装）

1. 安卓手机用 **Chrome / Edge** 打开 [发送端](https://sun-angel2.github.io/HeartRater/sender.html)，点「连接心率设备」选中手表。
2. 点 **「生成私有频道」**（默认频道是公开的，谁都能看）。
3. 点 **「复制观看链接」** 发给朋友，打开就是实时心率。

手机会自动保持屏幕常亮，手表断开会自己重连，不用刷新页面。
找不到手表时勾选「搜索所有蓝牙设备」。需要开启蓝牙和定位权限；iPhone 不能当发送端（浏览器限制），但可以当观看端。

### 用法 3：Minecraft 计分板（2 步）

1. 服务器 `server.properties` 开启 RCON（`enable-rcon=true`、`rcon.password=...`）。
2. 运行 `python HR-Sync-2-mc.py`，首次会生成 `mc_sync_config.json`，填好 RCON 密码和玩家数据源再跑一次即可。

支持两种数据源：桌面版的 HTTP 接口、网页版/云同步的 MQTT 频道。配置细节见 [进阶文档](docs/advanced.md)。

---

## 心率颜色

| 区间 | 颜色 | 含义 |
| :-- | :-- | :-- |
| < 100 | 🟢 绿 | 热身 / 轻松 |
| 100–120 | 🟡 黄 | 燃脂 |
| 120–140 | 🟠 橙 | 有氧 |
| > 140 | 🔴 红 | 无氧 / 极限 |

桌面版填了固定颜色（如 `#00FF00`）就不再变色。

## 常见问题

**手机打不开电脑分享的链接？**
按顺序检查：① 电脑防火墙放行 8088；② 电脑关掉 Clash/v2ray 等代理；③ IPv6 链接用手机流量（4G/5G）打开，内网链接需同一 WiFi。

**扫描不到手表？**
手表点亮屏幕并停在心率界面再扫；网页版勾选「搜索所有蓝牙设备」。软件按标准蓝牙心率服务过滤，支持 iQOO Watch GT 及大多数心率带/手表。

**会断连吗？**
桌面版和网页版都会自动重连（间隔逐步拉长，最长 15 秒），手表回到范围就自己恢复。超过 6 秒没数据会显示 `---`，不会卡在旧数字上。

**直播怎么叠加？**
观看端是纯黑背景，OBS 浏览器源直接引入，用「色值/滤色」滤镜去掉黑色即可；也支持 [Pulsoid 嵌入页](https://sun-angel2.github.io/HeartRater/pulsoid.html)。

## 进阶

编译打包、配置文件说明、私有频道、MC 网关配置、架构图 → **[docs/advanced.md](docs/advanced.md)**

## 许可证

[MIT](LICENSE)