<p align="center">
  <img src="assets/icon.png" alt="HeartRater" width="96">
</p>

<h1 align="center">HeartRater</h1>

<p align="center">把手表的心率，放到屏幕的角落里。</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v4.3-FF4D6D">
  <img src="https://img.shields.io/badge/Windows%2010%2F11-支持-2ECC71">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
  <img src="https://img.shields.io/badge/License-MIT-F1C40F">
</p>

<p align="center">
  <a href="https://github.com/sun-angel2/HeartRater/releases/latest">下载桌面版</a> ·
  <a href="https://sun-angel2.github.io/HeartRater/">网页观看端</a> ·
  <a href="docs/advanced.md">进阶文档</a> ·
  <a href="Readings.md">代码导读</a>
</p>

---

![HeartRater 主界面](docs/screenshot.png)

HeartRater 通过蓝牙读取手表或心率带的实时心率，然后显示到三个地方：

- **电脑屏幕角落**：一个只有数字的悬浮窗，打游戏、写代码时余光就能看到。
- **手机网页**：把链接发给朋友，对方点开就能看到你的实时心率。
- **Minecraft 计分板**：每个玩家的心率实时显示在服务器里。

手表离开范围会自动重连，连上之后基本不用再管。

## 目录

- [快速开始](#快速开始)
- [悬浮窗操作](#悬浮窗操作)
- [远程分享](#远程分享)
- [网页版（只用手机）](#网页版只用手机)
- [Minecraft 计分板](#minecraft-计分板)
- [心率颜色](#心率颜色)
- [常见问题](#常见问题)
- [v4.3 更新了什么](#v43-更新了什么)

## 快速开始

**准备**：一台带蓝牙的 Windows 10/11 电脑，一块支持标准心率服务的设备（iQOO Watch GT、小米手环、心率带等都可以）。

1. 到 [Releases](https://github.com/sun-angel2/HeartRater/releases/latest) 下载 `HeartRateMonitor_v4.3.exe`，放到任意文件夹，双击运行。不需要安装，也不需要 Python。
2. 点一下手表，让屏幕亮着并停在心率测量页面。
3. 在软件里点 **扫描设备**，在下拉框里选中手表，点 **连接设备**。

连接成功后屏幕上会出现一个绿色数字，这就是悬浮窗。下次打开软件会自动连接上次的手表。

> 第一次开启 Web 服务时，Windows 防火墙会弹窗询问，请把 **专用网络** 和 **公用网络** 都勾上。

<details>
<summary>软件打不开，或者提示"已经在运行"？</summary>

HeartRater 同一时间只能打开一个。如果双击后没有出现窗口，看一下任务栏或屏幕角落，它可能已经开着了。

如果软件启动时报错，错误信息会写到 exe 旁边的 <code>hr_error.log</code>，可以把这个文件发到 <a href="https://github.com/sun-angel2/HeartRater/issues">Issues</a>。

</details>

## 悬浮窗操作

| 想做什么 | 怎么做 |
| :-- | :-- |
| 移动位置 | 按住数字拖动 |
| 调整大小 | 把鼠标放在数字上滚动滚轮 |
| 暂时隐藏 | 在数字上点右键 |
| 再显示出来 | 在软件的「悬浮窗」页打开 **显示悬浮窗** |
| 游戏时不挡鼠标 | 打开 **鼠标穿透** 开关 |
| 固定成一种颜色 | 在「固定颜色」里填 `#00FF00` 这样的颜色值，点应用 |

位置和大小都会自动记住，下次打开还在原来的地方。

打开「鼠标穿透」后，悬浮窗不再接收任何鼠标操作。要拖动或关闭它，先回到软件里把这个开关关掉。

![远程分享设置](docs/screenshot-share.png)

## 远程分享

软件里有一个「远程分享」页，提供两种方式。

**方式一：Web 服务（同一个网络下用）**

打开 **Web 服务** 开关，软件会显示一个内网链接和一个 IPv6 链接。

- 内网链接形如 `http://192.168.1.10:8088`，手机连上和电脑相同的 WiFi 后打开。
- IPv6 链接形如 `http://[240e:...]:8088`，手机用流量也能打开，前提是电脑有公网 IPv6。

**方式二：MQTT 云同步（任何网络都能用）**

打开 **MQTT 云同步** 开关，点 **复制网页观看链接**，把链接发给朋友。朋友在任何网络下打开都能看到，不需要安装任何东西。

> 默认频道是公开的。只想让指定的人看到，先把「频道」改成别人猜不到的名字（例如 `heartrater/k9x2qp`），点应用，再复制观看链接。

两种方式可以同时打开，也可以都不开。

## 网页版（只用手机）

身边没有电脑时，可以用安卓手机当发送端。

1. 用 Chrome 或 Edge 打开 [发送端页面](https://sun-angel2.github.io/HeartRater/sender.html)，点「连接心率设备」，选中手表。
2. 点「生成私有频道」。
3. 点「复制观看链接」发给朋友。

发送端需要蓝牙和定位权限，手机会保持屏幕常亮。iPhone 受浏览器限制不能当发送端，但可以作为观看端。

## Minecraft 计分板

1. 在服务器的 `server.properties` 里开启 RCON：`enable-rcon=true`，并设置 `rcon.password`。
2. 运行 `python HR-Sync-2-mc.py`。第一次运行会生成 `mc_sync_config.json`，把 RCON 密码和玩家对应的心率来源填进去，再运行一次。

心率来源可以是桌面版的 Web 服务，也可以是 MQTT 频道。详细配置见 [进阶文档](docs/advanced.md#mc-网关配置-mc_sync_configjson)。

## 心率颜色

没有设置固定颜色时，数字会随心率区间自动变色。

| 心率 | 颜色 | 强度 |
| :-- | :-- | :-- |
| 低于 100 | 🟢 绿 | 热身、轻松 |
| 100 到 120 | 🟡 黄 | 燃脂 |
| 120 到 140 | 🟠 橙 | 有氧 |
| 高于 140 | 🔴 红 | 无氧、极限 |

主界面上的折线是最近 24 秒的心率走势。

## 常见问题

**显示"已连接 · 等待心率数据"，但一直没有数字**

软件已经连上手表，但手表没有在测心率。在手表上打开心率测量页面，数字就会出来。

**扫描不到手表**

先点亮手表屏幕，并停留在心率页面，再点扫描。如果还是找不到，让手表和电脑靠近一些，并在手机蓝牙设置里暂时断开手表的连接。

**显示"断线重连中"**

手表离开了电脑的蓝牙范围，或者手表主动断开了连接。软件会自动重试，间隔从 2 秒逐步加到 15 秒，手表回到范围内后会自动恢复。

**手机打不开电脑分享的链接**

按下面的顺序逐项检查：

1. Windows 防火墙是否放行了 8088 端口。
2. 电脑上的代理软件（Clash、v2ray 等）是否开着，开着的话先关掉。
3. 内网链接需要手机和电脑连接同一个 WiFi；IPv6 链接需要手机使用流量。

**直播时怎么叠加到画面里**

用 OBS 添加浏览器源，地址填观看链接。观看页是纯黑背景，给浏览器源加一个「色值/滤色」滤镜去掉黑色即可。

**想反馈问题或建议**

请到 [Issues](https://github.com/sun-angel2/HeartRater/issues) 提交。如果是软件报错，请附上 `hr_error.log` 文件。

## v4.3 更新了什么

- **修复了界面卡死的问题。** 之前的版本在开启 Web 服务后，如果有程序访问心率接口，整个窗口会失去响应。
- **全新的界面。** 深色卡片式布局，心率、连接状态、设备选择各自分区，设置项按用途分成三个标签页。
- **新的图标。** 软件图标、窗口左上角图标和任务栏图标统一为同一个。
- **新增心率趋势折线图**，显示最近 24 秒的变化。
- **悬浮窗支持鼠标穿透**，游戏时不会挡住鼠标操作。
- **悬浮窗数字重新绘制**，边缘更清晰，放大后没有彩色毛边。
- **新增崩溃日志。** 软件遇到错误时会把详情写入 `hr_error.log`。
- **只允许同时运行一个软件**，避免两个窗口互相抢占同一只手表。
- **断线时会显示原因和重试倒计时**，蓝牙错误会改成可以直接照做的提示。

## 开发

```bash
pip install -r requirements.txt
python hr.py
```

自己打包 exe：

```bash
pip install pyinstaller
pyinstaller HeartRateMonitor_v4.3.spec
```

配置文件、HTTP 接口、私有频道、MC 网关和 BLE 协议说明见 [docs/advanced.md](docs/advanced.md)。

## 许可证

[MIT](LICENSE)

HeartRater 不是医疗设备，显示的数据仅供运动和娱乐参考。
