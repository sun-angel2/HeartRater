# Advanced guide

[简体中文](advanced.md) · **English** · [日本語](advanced.ja.md)

For users who want to edit the configuration, build the app themselves or hook it up to a server. For everyday usage see the [README](../README.en.md).

## Architecture

```mermaid
graph TD
    Watch[Watch / chest strap] -->|BLE| PC[hr.py desktop]
    Watch -->|Web Bluetooth| Sender[sender.html Android phone]

    PC --> HUD[Desktop floating readout]
    PC -->|HTTP :8088 IPv4+IPv6| LAN[LAN / IPv6 web viewer]
    PC -->|MQTT publish| Broker[broker.emqx.io]
    Sender -->|MQTT publish| Broker

    Broker -->|MQTT subscribe| Viewer[index.html viewer]
    Broker -->|MQTT subscribe| MC[HR-Sync-2-mc.py gateway]
    LAN -->|HTTP polling| MC
    MC -->|RCON long connection| Server[Minecraft server scoreboard]
```

- The desktop app and the web sender share the same MQTT path, and the viewer does not care which side the data comes from.
- Every link reconnects automatically; more than 6 seconds without data means offline.

## Desktop configuration `hr_config.json`

Sits next to the exe and is generated automatically. Quit the app before editing it.

| Key | Default | Description |
| :-- | :-- | :-- |
| `size` | 60 | Floating readout font size (30–150, adjustable with the wheel) |
| `color` | `""` | Fixed colour `#RRGGBB`; leave empty to colour by zone |
| `hud_visible` / `hud_x` / `hud_y` | true / auto | Visibility and remembered position of the readout |
| `click_through` | false | Click-through for the readout (it then ignores all mouse input) |
| `win_w` / `win_h` / `win_x` / `win_y` | auto | Window size and position, saved on exit |
| `win_max` | false | Whether the window was maximised when the app last exited |
| `web` | false | Start the web service (port 8088) at launch |
| `mqtt` | false | Start MQTT cloud sync at launch |
| `topic` | `iqoo_watch_share/hr_data` | MQTT channel; a private one is recommended |
| `last_address` / `last_name` / `autoconnect` | — / — / true | Reconnect to the previous device at launch |

## HTTP API

`GET /api/hr` → `{"hr": 78, "connected": true, "ts": 1765000000.0, "device": "iQOO Watch GT"}`

- `hr` of 0 means offline or no data for more than 6 seconds (stale data is never left hanging).
- The web service binds both IPv4 `0.0.0.0` and IPv6 `::`, and really stops listening when the switch is turned off.

## Crash log `hr_error.log`

Sits next to the exe, written only when something goes wrong, and contains the time, where it happened (main thread / background thread / UI callback) and the full stack trace. It is not created during normal operation. Attach it to an issue when reporting a problem.

If `hr_error.log` has content after the app exits, an error occurred while it was running, even if the UI never showed one.

## Private MQTT channels

The default channel `iqoo_watch_share/hr_data` is public and anyone can subscribe. What to do instead:

1. On the desktop app, change the channel name under "MQTT sync" (for example `heartrater/any-random-string`) and click Apply; on the web sender, click "Generate private channel".
2. Share the link from "Copy viewer link" — it carries the `?topic=` parameter, so it just works when opened.
3. Both the viewer and the sender accept a `?topic=xxx` URL parameter, and the sender remembers the last channel.

The broker is the public `broker.emqx.io:1883` (WSS 8084 for the web). To self-host, change the constants at the top of `hr.py`.

## MC gateway configuration `mc_sync_config.json`

Generated on the first run of `HR-Sync-2-mc.py` (see `mc_sync_config.example.json`); it is gitignored.

```json
{
  "rcon": { "host": "127.0.0.1", "port": 25575, "password": "your-rcon-password" },
  "mqtt": { "broker": "broker.emqx.io", "port": 1883 },
  "poll_interval": 1,
  "auto_setup_objective": true,
  "players": {
    "your-minecraft-id": { "type": "http", "source": "http://[IPv6 address]:8088/api/hr" },
    "friend-minecraft-id": { "type": "mqtt", "topic": "heartrater/your-private-channel" }
  }
}
```

- RCON is a long-lived connection that reconnects on failure; nothing is sent while the heart rate is unchanged (re-sent every 60 seconds so a server restart does not lose the scores).
- `auto_setup_objective` creates the `heart_rate` objective automatically; to show it in the sidebar, run
  `scoreboard objectives setdisplay sidebar heart_rate` yourself.
- IPv6 addresses change, so for long-term use give the PC a DDNS domain, or simply use an MQTT source.

## Building (Windows)

```bash
pip install -r requirements.txt pyinstaller
pyinstaller HeartRateMonitor_v4.4.spec
# output: dist/HeartRateMonitor_v4.4.exe
```

Or just double-click `v4.4编译.bat`. BLE depends on bleak's WinRT backend, which the build hook collects automatically. The icon comes from `assets/app.ico` and is used both as the exe file icon and as the window icon; the `assets/` folder is bundled into the exe.

## Repository layout

```
hr.py                     desktop app (GUI + BLE + web + MQTT)
HR-Sync-2-mc.py           Minecraft scoreboard sync gateway
index.html                web viewer (MQTT subscription)
sender.html               web sender (Web Bluetooth + MQTT publish)
pulsoid.html              Pulsoid widget embed page (?id= / ?url= overrides)
assets/                   icons (app.ico multi-size, icon.png 512 px)
docs/                     advanced guides, screenshots and the demo GIF
HeartRateMonitor_v4.4.spec / v4.4编译.bat   build configuration
mc_sync_config.example.json  MC gateway config template
requirements.txt          Python dependencies
Readings.md               code walkthrough
```

## BLE protocol

Standard Heart Rate Service `0x180D` / characteristic `0x2A37`: bit0 of the first byte decides whether the heart rate is a uint8 or a uint16 (little-endian).
Scanning filters by the heart-rate service UUID in the advertisement, with name keywords (iQOO/Watch/Band and so on) as a fallback.