# Code walkthrough — v4.4

[简体中文](Readings.md) · **English** · [日本語](Readings.ja.md)

## 1. Overview

**Project:** HeartRater — a tool that reads and shares the heart rate of a watch.

**What it does:** reads the heart rate of a watch or chest strap over Bluetooth and shows it in a Windows floating readout, on a phone web page and in a live stream, and can mirror it to a Minecraft scoreboard.

**Tech stack:**

- Desktop: `customtkinter` (UI), `bleak` (BLE / WinRT), `flask` + `werkzeug` (web service), `paho-mqtt` (cloud sync), `pillow` (drawing the floating readout and the icon).
- Web: Web Bluetooth API, MQTT over WebSocket, Wake Lock.
- MC gateway: `requests`, `paho-mqtt`, `mcrcon`.

## 2. Desktop entry point `hr.py`

`hr.py` consists of four parts that never block one another; they exchange information through a small amount of shared data.

| Part | Runs on | Responsibility |
| :-- | :-- | :-- |
| `HRControlApp` | Tk main thread | UI, button handling, refreshing the display every 150 ms |
| `BleWorker` | Its own thread with its own asyncio loop | Scanning, connecting, subscribing to heart-rate notifications, reconnecting |
| `WebManager` / `MqttSync` | Their own background threads | Serving `/api/hr`, publishing heart rate to an MQTT channel |
| `HRWidget` | Tk main thread | The transparent floating readout |

### 2.1 Shared state

```python
STATE = {"hr": 0, "ts": 0.0, "connected": False, "name": ""}
LOCK = threading.RLock()
HISTORY = deque(maxlen=60)     # trend chart data
EVENT_Q = queue.Queue()         # background threads -> UI thread
```

- Every read of `STATE` goes through `snapshot()`, which copies the whole dict under the lock and returns it. The caller holds no lock afterwards, so locks never nest.
- `live_hr()` decides whether the data is still fresh: it returns a number only when connected and the last update is under 6 seconds old, otherwise 0. The web API, the UI and the MC gateway all rely on this rule, so a stale number is never left on screen after going offline.
- Background threads never touch the UI directly. They push events into `EVENT_Q` (`phase`, `hr`, `scan_done`, `error`) and the UI thread drains them in `_ui_tick`.

### 2.2 Bluetooth: `BleWorker`

- All BLE work runs in one event loop on a dedicated thread and receives four commands through a command queue: `scan`, `connect`, `disconnect`, `quit`.
- Scanning uses `BleakScanner.discover(return_adv=True)`, filtering first by the heart-rate service UUID in the advertisement, with device names containing iQOO, Watch, Band and similar keywords as a fallback.
- After connecting it subscribes to characteristic `0x2A37`. The callback reads bit0 of the first byte to tell whether the heart rate is a uint8 or a uint16.
- A dropped connection enters a reconnect loop with delays of 2, 4, 8 and finally 15 seconds. A manual disconnect or app exit breaks out of the loop.
- Bluetooth exceptions go through `friendly_error()`, which turns them into actionable messages — pairing problems, Bluetooth switched off, the watch not exposing the heart-rate service, and so on.

### 2.3 UI: `HRControlApp`

- The layout mixes `grid` and `pack`: a header, a status card, a device area and three tabs (Floating readout, Remote sharing, About). Every widget sets its colours explicitly and does not rely on a customtkinter theme file.
- `_ui_tick` runs every 150 ms, drains the event queue and compares state for changes. The number, the status text and the floating readout content are all cached, so unchanged content never triggers a repaint.
- There are five connection states: `idle`, `scanning`, `connecting`, `connected`, `reconnecting`. Within `connected` there are two displays, "has data" and "waiting for heart-rate data", so a watch that is not measuring is not mistaken for a dropped connection.
- The connect button doubles as disconnect: while connected or connecting, clicking it disconnects.
- The main window uses a `grid` layout and only the status card row carries a stretch weight, so when the window grows or shrinks the surplus or missing height is absorbed by the trend chart and everything else stays put.
- `_fit_window()` runs once at startup: it switches through the three tabs, measures the height each one needs, takes the maximum as the height of the tab area and then disables size propagation for that area. That is why switching tabs no longer changes the window size. It also sets the minimum window size and restores the size and position from the last session.

### 2.4 Floating readout: `HRWidget`

- Transparency comes from `overrideredirect` plus `-transparentcolor`, using the colour key `#000001`.
- The number is drawn by Pillow as an anti-aliased greyscale image and then composited onto the colour-key background. This avoids the colour fringing that system fonts produce against a transparent colour key.
- The font size is converted to pixels through `tk scaling`, so it looks the same at any Windows display scaling.
- Click-through is implemented by giving the window the `WS_EX_TRANSPARENT` extended style.
- After a drag, the coordinates are written to the config. The mouse wheel adjusts the font size between 30 and 150.

### 2.5 Web service and MQTT

- `WebManager` starts one `werkzeug` server on `::` and another on `0.0.0.0`, and shuts each one down individually so the port is released immediately.
- `/api/hr` returns `{hr, connected, ts, device}`. The root path returns a viewer page with its own heartbeat animation.
- `MqttSync` uses paho 2.x `connect_async` and lets the library handle reconnection. It publishes only after the connection is acknowledged, and publishes a single `hr=0` when the connection drops.

### 2.6 Stability measures

- **Crash log:** `sys.excepthook`, `threading.excepthook` and `Tk.report_callback_exception` are taken over, and exceptions are written to `hr_error.log` next to the exe.
- **Single instance:** a named mutex `HeartRater.Desktop.SingleInstance` is created at startup; if it already exists the app notifies the user and exits.
- **Shutdown:** save the config, stop BLE, MQTT and the web service, then call `os._exit(0)` to skip WinRT background-thread teardown during interpreter exit.
- **Taskbar icon:** `SetCurrentProcessExplicitAppUserModelID` makes the taskbar use the icon embedded in the exe.

## 3. Other files

### 3.1 `HR-Sync-2-mc.py` (Minecraft sync gateway)

- Configuration lives in `mc_sync_config.json` and is generated on first run.
- `RconLink` keeps a long-lived RCON connection and reconnects when it drops. It sends nothing while the heart rate is unchanged, and re-sends once every 60 seconds.
- Data sources can be HTTP polling or an MQTT subscription; the `heart_rate` objective is created at startup.

### 3.2 Web pages

- `sender.html`: connects to the watch with Web Bluetooth; supports auto-reconnect, keeping the screen awake, private channels and a `?topic=` parameter.
- `index.html`: the viewer page subscribing to an MQTT channel, driving the heartbeat animation from the actual heart rate, going offline automatically after 6 seconds without data, with a pure black background for OBS colour keying.
- `pulsoid.html`: embeds the Pulsoid widget, with `?id=` and `?url=` overrides.

### 3.3 Assets and packaging

- `assets/app.ico`: a multi-size icon from 16 to 256 pixels, used as the exe file icon and the window icon.
- `assets/icon.png`: a 512-pixel transparent icon used in the UI and in the README.
- `HeartRateMonitor_v4.4.spec`: the PyInstaller spec, collecting all resources of customtkinter and bleak and bundling the `assets/` folder.
- `v4.4编译.bat`: builds the exe with a single command.

## 4. Architecture

```mermaid
graph TD
    Watch[Watch / chest strap] -->|BLE| PC[hr.py desktop]
    Watch -->|Web Bluetooth| Sender[sender.html Android phone]

    PC --> HUD[Desktop floating readout]
    PC -->|HTTP :8088 dual-stack| LAN[LAN / IPv6 web viewer]
    PC -->|MQTT publish| Broker[broker.emqx.io]
    Sender -->|MQTT publish| Broker

    Broker -->|MQTT subscribe| Viewer[index.html viewer]
    Broker -->|MQTT subscribe| MC[HR-Sync-2-mc.py gateway]
    LAN -->|HTTP polling| MC
    MC -->|RCON long connection| Server[Minecraft scoreboard]
```

## 5. BLE protocol

The standard Heart Rate Service is `0x180D` and the heart-rate characteristic is `0x2A37`. The first byte of the value is a flags field: when bit0 is 1 the heart rate occupies two bytes (little-endian uint16), otherwise one byte (uint8).