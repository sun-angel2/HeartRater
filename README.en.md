<p align="center">
  <img src="assets/icon.png" alt="HeartRater" width="96">
</p>

<h1 align="center">HeartRater</h1>

<p align="center">Your heart rate, in the corner of your screen.</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v4.3-FF4D6D">
  <img src="https://img.shields.io/badge/Windows%2010%2F11-supported-2ECC71">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
  <img src="https://img.shields.io/badge/License-MIT-F1C40F">
</p>

<p align="center">
  <a href="README.md">简体中文</a> ·
  <b>English</b> ·
  <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://github.com/sun-angel2/HeartRater/releases/latest">Download for Windows</a> ·
  <a href="https://sun-angel2.github.io/HeartRater/">Web viewer</a> ·
  <a href="docs/advanced.en.md">Advanced guide</a> ·
  <a href="Readings.en.md">Code walkthrough</a>
</p>

---

![Interface demo: the floating readout, remote sharing and about pages](docs/demo.gif)

**The problem:** when you are gaming, coding or streaming and want to know how fast your heart is beating, you have to glance at your watch or drop out of fullscreen to reach for your phone.

HeartRater reads the heart rate from a watch or chest strap over Bluetooth and keeps it in the corner of the screen, so a single glance tells you everything.

**Who it is for:** anyone with a smartwatch or chest strap who spends the day at a computer — players who want to watch their heart rate mid-match, developers who want a reminder to stop sitting still, streamers who want viewers to see how nervous they are. No extra hardware, no phone propped next to the monitor.

- **Always-on floating readout** — just the number and a 24-second trend line in a corner, colour-coded by heart-rate zone.
- **Share with one link** — send the web link to a friend or your viewers; they open it in a browser and see your live heart rate, with nothing to install.
- **Reconnects by itself** — once the watch leaves Bluetooth range and comes back, the app reconnects on its own.
- **Works in-game** — a Minecraft server scoreboard can show every player's heart rate live.
- **Click-through mode** — during fullscreen games the number floats over the picture while your mouse still reaches whatever is underneath.
- **No installation** — one exe, no Python needed; window position and settings are remembered for next time.

## Contents

- [Screenshots](#screenshots)
- [Quick start](#quick-start)
- [Floating readout controls](#floating-readout-controls)
- [Remote sharing](#remote-sharing)
- [Web version (phone only)](#web-version-phone-only)
- [Minecraft scoreboard](#minecraft-scoreboard)
- [Heart-rate colours](#heart-rate-colours)
- [FAQ](#faq)
- [What's new in v4.3](#whats-new-in-v43)

## Screenshots

| Floating readout | Remote sharing | About |
| :--: | :--: | :--: |
| <img src="docs/screenshot.png" width="250"> | <img src="docs/screenshot-share.png" width="250"> | <img src="docs/screenshot-about.png" width="250"> |

The window itself only handles connecting and settings; the readout you actually look at floats on the desktop separately and stays there even with the window closed.

## Quick start

**What you need**

| Item | Requirement |
| :-- | :-- |
| PC | Windows 10 / 11 with Bluetooth (desktops need a USB Bluetooth adapter) |
| Watch or chest strap | Supports the standard Heart Rate Service: iQOO Watch GT, Xiaomi Smart Band, Huawei Band, Garmin, and most chest straps |
| Phone (optional) | To open the web viewer; Android and iPhone both work |

**Three steps**

1. Download `HeartRateMonitor_v4.3.exe` from [Releases](https://github.com/sun-angel2/HeartRater/releases/latest), put it in any folder and double-click it. No installation and no Python required.
2. Tap your watch so the screen stays on and shows the heart-rate screen.
3. In the app, click **Scan devices**, pick your watch from the dropdown and click **Connect**.

Once connected, a green number appears in the corner of the screen: that is the floating readout. The next time you start the app it reconnects to the same watch automatically.

**Can't connect? Check this first**

| Symptom | Likely cause |
| :-- | :-- |
| The watch is not in the list | The watch screen is off or not on the heart-rate screen; or the watch is still paired to your phone — disconnect it there first |
| It says "Connected" but no number appears | The watch is not measuring; open the heart-rate screen on the watch |
| The number shows up then disappears | The watch left Bluetooth range, or it stopped the heart-rate measurement itself |
| A phone cannot open the shared link | The firewall blocks port 8088, or proxy software is running on the PC |

> The first time you enable the web service, Windows Firewall will ask for permission. Tick both **Private networks** and **Public networks**.

<details>
<summary>The app won't open, or says "already running"?</summary>

HeartRater only allows one instance at a time. If no window appeared after you double-clicked, check the taskbar or the corner of the screen — it may already be running.

If the app fails at startup, the details are written to <code>hr_error.log</code> next to the exe. You can attach that file to an <a href="https://github.com/sun-angel2/HeartRater/issues">issue</a>.

</details>

## Floating readout controls

| What you want | How to do it |
| :-- | :-- |
| Move it | Drag the number |
| Resize it | Scroll the mouse wheel over the number |
| Hide it for now | Right-click the number |
| Bring it back | Turn on **Show floating readout** in the "Floating readout" tab |
| Keep it out of the way while gaming | Turn on **Click-through** |
| Pin it to a single colour | Enter a colour such as `#00FF00` under **Fixed colour** and click Apply |

Position and size are remembered, so it comes back exactly where you left it.

With click-through enabled, the readout no longer receives any mouse input. To move or close it, turn the option off in the app first.

## Remote sharing

The **Remote sharing** tab offers two ways to share.

**Option 1: web service (same network)**

Turn on **Web service** and the app shows a LAN link and an IPv6 link.

- The LAN link looks like `http://192.168.1.10:8088`; open it on a phone connected to the same WiFi as the PC.
- The IPv6 link looks like `http://[240e:...]:8088`; it also works over mobile data, as long as the PC has a public IPv6 address.

**Option 2: MQTT sync (works on any network)**

Turn on **MQTT sync**, click **Copy viewer link** and send that link to a friend. It opens on any network, with nothing to install.

> The default channel is public. If you only want specific people to see it, change **Channel** to something nobody would guess (for example `heartrater/k9x2qp`), click Apply, then copy the viewer link.

You can enable both options at once, or neither.

## Web version (phone only)

If no computer is at hand, an Android phone can act as the sender.

1. Open the [sender page](https://sun-angel2.github.io/HeartRater/sender.html) in Chrome or Edge and click "Connect heart-rate device", then pick your watch.
2. Click "Generate private channel".
3. Click "Copy viewer link" and send it to a friend.

The sender needs Bluetooth and location permission, and the phone screen stays awake. iPhones cannot act as a sender because of browser limitations, but they work fine as a viewer.

## Minecraft scoreboard

1. Enable RCON in the server's `server.properties`: set `enable-rcon=true` and a `rcon.password`.
2. Run `python HR-Sync-2-mc.py`. The first run creates `mc_sync_config.json`; fill in the RCON password and each player's heart-rate source, then run it again.

A source can be the desktop app's web service or an MQTT channel. See the [advanced guide](docs/advanced.en.md#mc-gateway-configuration-mc_sync_configjson) for details.

## Heart-rate colours

Without a fixed colour, the number changes with your heart-rate zone.

| Heart rate | Colour | Zone |
| :-- | :-- | :-- |
| Below 100 | 🟢 Green | Warm-up, easy |
| 100 to 120 | 🟡 Yellow | Fat burn |
| 120 to 140 | 🟠 Orange | Aerobic |
| Above 140 | 🔴 Red | Anaerobic, maximum |

The line on the main window shows the last 24 seconds.

## FAQ

**It says "Connected · waiting for heart rate" but no number appears**

The app is connected, but the watch is not measuring. Open the heart-rate screen on the watch and the number will show up.

**The watch cannot be found when scanning**

Wake the watch screen and leave it on the heart-rate screen before scanning. If it still does not appear, move the watch closer to the PC and temporarily disconnect it in your phone's Bluetooth settings.

**It says "Reconnecting"**

The watch left Bluetooth range, or it dropped the connection itself. The app retries automatically, backing off from 2 seconds up to 15 seconds, and recovers once the watch is back in range.

**A phone cannot open the link shared by the PC**

Check these in order:

1. Whether Windows Firewall allows port 8088.
2. Whether proxy software on the PC (Clash, v2ray, etc.) is running — turn it off first.
3. LAN links need the phone and the PC on the same WiFi; IPv6 links need the phone on mobile data.

**How do I overlay it on a stream?**

Add a browser source in OBS and use the viewer link as its URL. The viewer page has a pure black background; add a "Luma/Colour key" filter to the source to remove the black.

**Feedback and suggestions**

Please open an [issue](https://github.com/sun-angel2/HeartRater/issues). If the app crashed, attach `hr_error.log`.

## What's new in v4.3

- **Fixed a UI freeze.** In earlier versions, once the web service was on, any program calling the heart-rate endpoint would lock up the whole window.
- **A brand-new interface.** Dark card layout, with heart rate, connection state and device selection each in their own area, and settings grouped into three tabs.
- **A new icon.** The app icon, the title-bar icon and the taskbar icon are now the same.
- **A heart-rate trend line** showing the last 24 seconds.
- **Click-through support** for the floating readout, so it never blocks the mouse in games.
- **Redrawn floating numbers**, with cleaner edges and no colour fringing when scaled up.
- **A crash log.** Errors are written to `hr_error.log` with full details.
- **Single instance only**, so two windows can no longer fight over the same watch.
- **Disconnects now show the reason and a retry countdown**, and Bluetooth errors are rewritten as instructions you can actually follow.
- **The window can be resized freely** and remembers its size and position. All three tabs share the same height, so switching tabs no longer changes the window size.
- **A preview on the "Floating readout" tab**, so you can see the effect while adjusting size and colour.

## Development

```bash
pip install -r requirements.txt
python hr.py
```

Build the exe yourself:

```bash
pip install pyinstaller
pyinstaller HeartRateMonitor_v4.3.spec
```

Configuration file, HTTP API, private channels, the Minecraft gateway and the BLE protocol are documented in [docs/advanced.en.md](docs/advanced.en.md).

## License

[MIT](LICENSE)

HeartRater is not a medical device. The data it shows is for sports and entertainment reference only.