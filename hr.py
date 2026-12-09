# -*- coding: utf-8 -*-
"""
HeartRater 心率助手 v4.4
- 桌面 HUD 悬浮窗：纯数字、拖动、滚轮缩放、右键隐藏、可鼠标穿透、位置记忆
- BLE 心率设备：按心率服务过滤扫描、断线指数退避自动重连、启动自动连接上次设备
- Web 服务：IPv4/IPv6 双栈，可真实启停
- MQTT 云同步：桌面心率直推网页观看端
- 崩溃日志：hr_error.log（与 exe 同目录）
"""
import asyncio
import ctypes
import json
import math
import os
import queue
import re
import socket
import struct
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from collections import deque
from urllib.parse import quote

import customtkinter as ctk
import tkinter as tk
from PIL import Image
from flask import Flask, jsonify, render_template_string
from werkzeug.serving import make_server
from bleak import BleakClient, BleakScanner
import paho.mqtt.client as mqtt

# ---------------- 常量 ----------------
APP_NAME = "HeartRater"
APP_VERSION = "4.4"
REPO_URL = "https://github.com/sun-angel2/HeartRater"
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_CHAR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
WEB_PORT = 8088
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
DEFAULT_TOPIC = "iqoo_watch_share/hr_data"
PAGES_VIEWER = "https://sun-angel2.github.io/HeartRater/index.html"
STALE_SEC = 6                 # 超过该秒数没有新心率视为无数据
NAME_HINTS = ("iqoo", "watch", "band", "heart", "amazfit", "garmin", "fitbit", "huawei", "honor")
HISTORY_LEN = 60              # 趋势图保留的点数

SMOKE = "--smoke" in sys.argv
SHOT_PATH = None
SHOT_TAB = 0
if "--shot" in sys.argv:
    i = sys.argv.index("--shot")
    if i + 1 < len(sys.argv):
        SHOT_PATH = sys.argv[i + 1]
if "--tab" in sys.argv:
    i = sys.argv.index("--tab")
    if i + 1 < len(sys.argv):
        SHOT_TAB = int(sys.argv[i + 1])

BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "hr_config.json")
ERROR_LOG = os.path.join(BASE_DIR, "hr_error.log")

DEFAULT_CFG = {
    "size": 60, "color": "", "hud_visible": True, "hud_x": None, "hud_y": None,
    "click_through": False, "web": False, "mqtt": False, "topic": DEFAULT_TOPIC,
    "last_address": "", "last_name": "", "autoconnect": True,
    "win_w": None, "win_h": None, "win_x": None, "win_y": None, "win_max": False,
}

# ---------------- 配色 ----------------
BG = "#141418"
CARD = "#1E1E24"
CARD2 = "#2A2A33"
CARD2_HOVER = "#34343F"
LINE = "#34343E"
TRACK = "#3C3C48"
TEXT = "#F4F4F7"
MUTED = "#8E8E9B"
ACCENT = "#FF4D6D"
ACCENT_HOVER = "#E8405F"
OK = "#2ECC71"
WARN = "#F1C40F"
ORANGE = "#E67E22"
DANGER = "#E74C3C"
KEY_RGB = (0, 0, 1)           # 悬浮窗透明色键
KEY_HEX = "#000001"


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = os.path.join(base, rel)
        if os.path.exists(p):
            return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel)


ICON_PATH = resource_path("assets/app.ico")
ICON_PNG = resource_path("assets/icon.png")

_FONTS = {}


def F(size=13, weight="normal"):
    key = (size, weight)
    if key not in _FONTS:
        _FONTS[key] = ctk.CTkFont(family="Microsoft YaHei UI", size=size, weight=weight)
    return _FONTS[key]


def NUM(size, weight="bold"):
    return ("Segoe UI", size, weight)


# ---------------- 崩溃日志 ----------------
def log_exception(kind, text):
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write("\n===== %s %s =====\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, text))
    except Exception:
        pass


def install_crash_log():
    def main_hook(t, v, tb):
        log_exception("EXC", "".join(traceback.format_exception(t, v, tb)))
        try:
            from tkinter import messagebox
            messagebox.showerror(APP_NAME + " 出错了",
                                 "程序遇到一个错误。\n详情已记录到：\n" + ERROR_LOG)
        except Exception:
            pass

    def thread_hook(a):
        log_exception("THREAD", "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))

    def tk_hook(self, exc, val, tb):
        log_exception("TK", "".join(traceback.format_exception(exc, val, tb)))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook
    tk.Tk.report_callback_exception = tk_hook


def acquire_single_instance():
    """防止重复启动：两个实例会抢同一只手表并互相把对方顶掉线。"""
    if sys.platform != "win32":
        return True
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    handle = k32.CreateMutexW(None, False, "HeartRater.Desktop.SingleInstance")
    if handle and k32.GetLastError() == 183:          # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(0, "HeartRater 已经在运行了，请看任务栏或右下角托盘。",
                                         "HeartRater", 0x40)
        return False
    return True


def virtual_screen():
    """所有显示器合在一起的虚拟桌面范围：(x, y, 宽, 高)。"""
    try:
        u = ctypes.windll.user32
        return u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    except Exception:
        return 0, 0, 1920, 1080


def set_app_user_model_id():
    """让任务栏/Alt-Tab 使用 exe 内嵌图标进行分组。"""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("sun-angel2.HeartRater")
        except Exception:
            pass


# ---------------- 配置 ----------------
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            cfg.update(loaded)
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass


# ---------------- 共享状态（后台线程写，UI 线程读） ----------------
STATE = {"hr": 0, "ts": 0.0, "connected": False, "name": ""}
LOCK = threading.RLock()
HISTORY = deque(maxlen=HISTORY_LEN)
HISTORY_VER = [0]
EVENT_Q = queue.Queue()          # 后台线程 -> UI 线程的事件队列


def snapshot():
    """一次性在锁内取出全部状态，避免锁嵌套。"""
    with LOCK:
        return dict(STATE)


def live_hr(s=None):
    s = s if s is not None else snapshot()
    if s.get("connected") and time.time() - s["ts"] <= STALE_SEC:
        return s["hr"]
    return 0


def fresh_hr():
    return live_hr()


def push_hr(hr, connected=True, name=None):
    with LOCK:
        STATE["hr"] = hr
        STATE["ts"] = time.time()
        STATE["connected"] = connected
        if name:
            STATE["name"] = name
        if hr > 0:
            HISTORY.append(hr)
            HISTORY_VER[0] += 1


def mark_offline(name=None):
    with LOCK:
        STATE["hr"] = 0
        STATE["connected"] = False
        if name is not None:
            STATE["name"] = name


def zone_color(hr):
    if hr < 100:
        return OK
    if hr < 120:
        return WARN
    if hr < 140:
        return ORANGE
    return DANGER


def friendly_error(e):
    s = str(e).lower()
    if "timed out" in s or "timeout" in s:
        return "连接超时：请靠近手表，并点亮手表屏幕"
    if "characteristic" in s or "not found" in s or "service" in s:
        return "手表未开放心率服务：请关闭手机端的实时心率监测后重试"
    if "pair" in s or "pin" in s or "denied" in s:
        return "需要配对：请在手表上确认配对请求"
    if "radio" in s or "adapter" in s or "disabled" in s or "turn" in s:
        return "电脑蓝牙不可用：请检查蓝牙开关"
    return "连接失败：" + str(e)[:60]


# ---------------- Web 服务（可真实启停，IPv4+IPv6 双栈） ----------------
flask_app = Flask(__name__)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>HeartRater 实时心率</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Cpath d='M50 88C20 66 8 50 8 34 8 20 19 11 31 11c8 0 15 4 19 11 4-7 11-11 19-11 12 0 23 9 23 23 0 16-12 32-42 54z' fill='%23FF4D6D'/%3E%3Cpath d='M14 50h20l6-14 10 28 7-16 5 8h24' fill='none' stroke='%23fff' stroke-width='7' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<style>
  body { background:#141418; color:#F4F4F7; font-family:'Segoe UI','Microsoft YaHei',sans-serif; display:flex;
         flex-direction:column; align-items:center; justify-content:center; height:100vh; margin:0; overflow:hidden; }
  #hr { font-size:96px; font-weight:bold; color:#2ECC71; min-width:180px; text-align:center; line-height:1.1; }
  .label { font-size:18px; color:#8E8E9B; letter-spacing:4px; }
  .footer { position:fixed; bottom:12px; font-size:12px; color:#55555F; }
  .heart { width:88px; height:88px; margin-bottom:14px; }
  .heart svg { width:100%; height:100%; }
  .beating { animation: heartbeat var(--beat,1s) ease-in-out infinite; }
  @keyframes heartbeat {
    0%,100% { transform:scale(1); } 15% { transform:scale(1.18); }
    30% { transform:scale(1); } 45% { transform:scale(1.1); } 60% { transform:scale(1); }
  }
</style>
</head>
<body>
  <div class="heart" id="heart">
    <svg viewBox="0 0 100 100"><path d="M50 88C20 66 8 50 8 34 8 20 19 11 31 11c8 0 15 4 19 11 4-7 11-11 19-11 12 0 23 9 23 23 0 16-12 32-42 54z" fill="#FF4D6D"/><path d="M14 50h20l6-14 10 28 7-16 5 8h24" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg>
  </div>
  <div id="hr">--</div>
  <div class="label">BPM</div>
  <div class="footer">HeartRater</div>
<script>
  const hrEl = document.getElementById('hr'), heart = document.getElementById('heart');
  async function tick() {
    try {
      const d = await (await fetch('/api/hr')).json();
      if (d.hr > 0) {
        hrEl.textContent = d.hr; hrEl.style.color = '#2ECC71';
        heart.style.setProperty('--beat', (60 / d.hr).toFixed(2) + 's');
        heart.classList.add('beating');
      } else {
        hrEl.textContent = '--'; hrEl.style.color = '#6A6A76';
        heart.classList.remove('beating');
      }
    } catch (e) {
      hrEl.textContent = '--'; hrEl.style.color = '#6A6A76';
      heart.classList.remove('beating');
    }
  }
  tick(); setInterval(tick, 1000);
</script>
</body>
</html>
"""


@flask_app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@flask_app.route("/api/hr")
def api_hr():
    s = snapshot()
    return jsonify(hr=live_hr(s), connected=s["connected"], ts=s["ts"], device=s["name"])


class WebManager:
    """IPv4 与 IPv6 各起一个 werkzeug 服务，关闭时真正 shutdown。"""

    def __init__(self):
        self.servers = []

    @property
    def running(self):
        return bool(self.servers)

    def start(self):
        if self.running:
            return True
        for host in ("::", "0.0.0.0"):
            try:
                srv = make_server(host, WEB_PORT, flask_app, threaded=True)
            except OSError:
                continue
            self.servers.append(srv)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        return self.running

    def stop(self):
        for srv in self.servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self.servers = []


WEB = WebManager()

# ---------------- MQTT 云同步 ----------------
class MqttSync:
    def __init__(self):
        self.client = None
        self.topic = DEFAULT_TOPIC
        self.online = False

    def start(self, topic):
        self.topic = topic or DEFAULT_TOPIC
        if self.client:
            return
        try:
            c = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                            client_id="heartrater-" + uuid.uuid4().hex[:8])
            c.reconnect_delay_set(min_delay=1, max_delay=15)
            c.on_connect = self._on_connect
            c.on_disconnect = self._on_disconnect
            c.connect_async(MQTT_BROKER, MQTT_PORT, keepalive=60)
            c.loop_start()
            self.client = c
        except Exception:
            log_exception("MQTT", traceback.format_exc())

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        self.online = not getattr(reason_code, "is_failure", False)
        EVENT_Q.put(("mqtt", self.online, ""))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.online = False
        EVENT_Q.put(("mqtt", False, ""))

    def publish(self, hr):
        if self.client and self.online:
            try:
                self.client.publish(self.topic, json.dumps({"hr": hr, "ts": time.time()}), qos=0)
            except Exception:
                pass

    def stop(self):
        if self.client:
            try:
                self.publish(0)
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
            self.client = None
            self.online = False


MQTT_SYNC = MqttSync()


# ---------------- BLE 后台（单线程单事件循环，命令驱动状态机） ----------------
class BleWorker:
    def __init__(self):
        self.thread = None
        self.loop = None
        self.cmd_q = None
        self.stop_flag = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def send(self, *cmd):
        if self.loop and self.cmd_q is not None:
            try:
                self.loop.call_soon_threadsafe(self.cmd_q.put_nowait, cmd)
            except RuntimeError:
                pass

    def quit(self):
        if self.loop and self.stop_flag is not None:
            try:
                self.loop.call_soon_threadsafe(self.stop_flag.set)
            except RuntimeError:
                pass
            self.send("quit")
            if self.thread:
                self.thread.join(timeout=1.0)

    def _run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.cmd_q = asyncio.Queue()
        self.stop_flag = asyncio.Event()
        try:
            self.loop.run_until_complete(self._main())
        except Exception:
            log_exception("BLE-LOOP", traceback.format_exc())
        finally:
            self.loop.close()
            self.loop = None

    async def _main(self):
        conn_task = None

        async def cancel_conn():
            nonlocal conn_task
            if conn_task:
                conn_task.cancel()
                try:
                    await conn_task
                except (asyncio.CancelledError, Exception):
                    pass
                conn_task = None

        while not self.stop_flag.is_set():
            try:
                cmd = await asyncio.wait_for(self.cmd_q.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            op = cmd[0]
            if op == "quit":
                break
            elif op == "scan":
                await self._scan()
            elif op == "connect":
                await cancel_conn()
                conn_task = asyncio.create_task(self._connect_loop(cmd[1], cmd[2]))
            elif op == "disconnect":
                await cancel_conn()
                mark_offline("")
                EVENT_Q.put(("phase", "idle", ""))
        await cancel_conn()

    async def _scan(self):
        EVENT_Q.put(("phase", "scanning", ""))
        found = {}
        try:
            devices = await BleakScanner.discover(timeout=5.0, return_adv=True)
            for addr, item in devices.items():
                dev, adv = item[0], item[1]
                name = dev.name or adv.local_name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                if HR_SERVICE_UUID in uuids or any(k in name.lower() for k in NAME_HINTS):
                    key = f"{name or '未知设备'} ({addr})"
                    found[key] = dev.address
        except Exception as e:
            EVENT_Q.put(("error", "扫描失败：" + friendly_error(e)))
        EVENT_Q.put(("scan_done", found))

    def _on_hr(self, sender, data):
        try:
            flags = data[0]
            hr = struct.unpack("<H", data[1:3])[0] if flags & 0x1 else struct.unpack("<B", data[1:2])[0]
        except Exception:
            return
        if hr > 0:
            push_hr(hr)
            EVENT_Q.put(("hr", hr))
            MQTT_SYNC.publish(hr)

    async def _connect_loop(self, addr, name):
        attempt = 0
        client = None
        try:
            while not self.stop_flag.is_set():
                if attempt == 0:
                    EVENT_Q.put(("phase", "connecting", ""))
                client = None
                try:
                    client = BleakClient(addr, timeout=15.0)
                    await client.connect()
                    if not client.is_connected:
                        raise ConnectionError("连接失败")
                    with LOCK:
                        STATE.update(hr=0, ts=0.0, connected=True, name=name)
                    with LOCK:
                        HISTORY.clear()
                        HISTORY_VER[0] += 1
                    EVENT_Q.put(("phase", "connected", name))
                    attempt = 0
                    await client.start_notify(HR_CHAR_UUID, self._on_hr)
                    while client.is_connected and not self.stop_flag.is_set():
                        await asyncio.sleep(0.5)
                    try:
                        if client.is_connected:
                            await client.stop_notify(HR_CHAR_UUID)
                    except Exception:
                        pass
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    EVENT_Q.put(("error", friendly_error(e)))
                finally:
                    if client:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                mark_offline(name)
                MQTT_SYNC.publish(0)
                EVENT_Q.put(("hr", 0))
                if self.stop_flag.is_set():
                    break
                attempt += 1
                delay = min(2 * (2 ** (attempt - 1)), 15)      # 2,4,8,15,15...
                EVENT_Q.put(("phase", "reconnecting", f"第{attempt}次 · {delay}秒后重试"))
                await asyncio.sleep(delay)
        except asyncio.CancelledError:
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            mark_offline(name)
            MQTT_SYNC.publish(0)


BLE = BleWorker()


# ---------------- 趋势图 ----------------
class Sparkline(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg=CARD, highlightthickness=0, bd=0, height=52)
        self.bind("<Configure>", lambda e: self.redraw())

    def redraw(self, color=ACCENT):
        self.delete("all")
        with LOCK:
            values = list(HISTORY)
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 10:
            return
        values = [None] * (HISTORY_LEN - len(values)) + values
        real = [v for v in values if v is not None]
        if len(real) < 2:
            return
        lo, hi = min(real), max(real)
        if hi - lo < 15:
            mid = (hi + lo) / 2
            lo, hi = mid - 7.5, mid + 7.5
        pad = 4
        pts = [(i / (HISTORY_LEN - 1) * w, h - pad - (v - lo) / (hi - lo) * (h - 2 * pad))
               for i, v in enumerate(values) if v is not None]
        self.create_polygon(pts + [(pts[-1][0], h), (pts[0][0], h)], fill="#33222B", outline="")
        self.create_line(pts, fill=color, width=2, smooth=True)
        x, y = pts[-1]
        self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline=CARD)


# ---------------- HUD 悬浮窗 ----------------
class HRWidget(ctk.CTkToplevel):
    def __init__(self, master, cfg):
        super().__init__(master, fg_color="#000001")
        self.withdraw()
        self.cfg = cfg
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.wm_attributes("-transparentcolor", "#000001")
        self._cache = None

        try:
            self.iconbitmap(ICON_PATH)
            self.after(300, lambda: self.iconbitmap(ICON_PATH))
        except Exception:
            pass

        # 数字用 Pillow 灰度抗锯齿绘制，避免系统字体在透明色键上出现彩色毛边
        self.label_hr = tk.Label(self, bg=KEY_HEX, bd=0, highlightthickness=0)
        self.label_hr.pack()
        self._photo = None
        self._cache = None
        self._font_cache = {}
        self.refresh(0, "", int(cfg["size"]))

        for w in (self.label_hr,):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)
            w.bind("<ButtonRelease-1>", self._end_drag)
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<Button-3>", lambda e: master.set_hud_visible(False))

        if cfg.get("hud_x") is not None and cfg.get("hud_y") is not None:
            self.geometry(f"+{int(cfg['hud_x'])}+{int(cfg['hud_y'])}")
        else:
            self.update_idletasks()
            self.geometry(f"+{max(0, self.winfo_screenwidth() - 260)}+90")
        self.set_click_through(bool(cfg.get("click_through")))
        if cfg.get("hud_visible", True):
            self.deiconify()

    def set_click_through(self, on):
        if sys.platform != "win32":
            return
        try:
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT = -20, 0x80000, 0x20
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style = (style | WS_EX_TRANSPARENT) if on else (style & ~WS_EX_TRANSPARENT)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
        except Exception:
            log_exception("HUD-CLICKTHROUGH", traceback.format_exc())

    def _start_drag(self, e):
        self._ox, self._oy = e.x, e.y

    def _do_drag(self, e):
        self.geometry(f"+{self.winfo_x() + e.x - self._ox}+{self.winfo_y() + e.y - self._oy}")

    def _end_drag(self, e):
        self.cfg["hud_x"], self.cfg["hud_y"] = self.winfo_x(), self.winfo_y()
        self.master.schedule_save()

    def _on_wheel(self, e):
        size = max(30, min(150, int(self.cfg["size"]) + (4 if e.delta > 0 else -4)))
        self.master.set_size(size)

    def _font(self, px):
        if px not in self._font_cache:
            try:
                from PIL import ImageFont
                self._font_cache[px] = ImageFont.truetype("segoeuib.ttf", px)
            except Exception:
                self._font_cache[px] = None
        return self._font_cache[px]

    def render(self, text, col, size):
        """返回 RGBA 图像（透明底），按当前屏幕缩放换算像素字号。"""
        from PIL import Image, ImageDraw, ImageFont
        px = max(12, int(size * float(self.tk.call("tk", "scaling"))))
        font = self._font(px) or ImageFont.load_default(size=px)
        tmp = Image.new("RGBA", (8, 8))
        l, t, r, b = ImageDraw.Draw(tmp).textbbox((0, 0), text, font=font)
        img = Image.new("RGBA", (r - l + 8, b - t + 8), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((4 - l, 4 - t), text, font=font, fill=col)
        return img

    def refresh(self, hr, color, size):
        """仅在内容变化时重绘。"""
        text = str(hr) if hr > 0 else "---"
        col = (color or zone_color(hr)) if hr > 0 else "#969696"
        key = (text, col, int(size))
        if key == self._cache:
            return
        self._cache = key
        try:
            from PIL import Image, ImageTk
            img = self.render(text, col, int(size))
            canvas = Image.new("RGBA", img.size, KEY_RGB + (255,))
            canvas.alpha_composite(img)
            self._photo = ImageTk.PhotoImage(canvas.convert("RGB"))
            self.label_hr.configure(image=self._photo)
            self.geometry(f"{img.width}x{img.height}")
        except Exception:
            log_exception("HUD-RENDER", traceback.format_exc())


# ---------------- 主控制面板 ----------------
class HRControlApp(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.cfg = load_cfg()
        self.title(APP_NAME)
        self.resizable(True, True)
        self._closing = False
        self._save_job = None
        self._tick_job = None
        self._phase = "idle"
        self._phase_detail = ""
        self._last_error = ""
        self._status_cache = None
        self._big_cache = None
        self._hist_seen = -1
        self._hud_gone = False
        self._target_addr = None
        self._target_name = None
        self.device_list = {}

        try:
            self.iconbitmap(ICON_PATH)
            self.after(300, lambda: self.iconbitmap(ICON_PATH))
        except Exception:
            pass

        self.hr_widget = HRWidget(self, self.cfg)
        self._setup_ui()
        BLE.start()
        self.protocol("WM_DELETE_WINDOW", self._on_closing)
        self._tick_job = self.after(150, self._ui_tick)

        if SHOT_PATH:
            self.geometry("+80+60")
            self._restore_tab = ["悬浮窗", "远程分享", "关于"][SHOT_TAB]
            self.tabs.set(self._restore_tab)
            self._start_demo()
            self.attributes("-topmost", True)
            self.hr_widget.withdraw()
            self.after(4200, lambda: self._grab_window(SHOT_PATH))
            return
        if SMOKE:
            self.after(1500, self._on_closing)
            return

        if self.cfg.get("web"):
            self.web_var.set(True)
            self._toggle_web()
        if self.cfg.get("mqtt"):
            self.mqtt_var.set(True)
            self._toggle_mqtt()
        if self.cfg.get("autoconnect", True) and self.cfg.get("last_address"):
            self._remember_last_device()
            self.after(600, self._start_connect)

    # ---------- UI ----------
    def _setup_ui(self):
        # 顶栏
        header = ctk.CTkFrame(self, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)              # 多出或缺少的高度都由折线图承担
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        try:
            self._logo = ctk.CTkImage(Image.open(ICON_PNG), size=(30, 30))
            ctk.CTkLabel(header, image=self._logo, text="").pack(side="left", padx=(0, 8))
        except Exception:
            pass
        ctk.CTkLabel(header, text=APP_NAME, font=F(17, "bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(header, text="v" + APP_VERSION, font=F(10), text_color=MUTED).pack(side="left", padx=(6, 0), pady=(5, 0))

        # 状态卡
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        card.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 8))
        self.status_dot = ctk.CTkLabel(card, text="●", font=("Arial", 13), text_color=DANGER)
        self.status_dot.grid(row=0, column=0, padx=(14, 3), pady=(9, 0), sticky="w")
        self.conn_label = ctk.CTkLabel(card, text="未连接", font=F(12, "bold"), text_color=TEXT, anchor="w")
        self.conn_label.grid(row=0, column=1, padx=(2, 0), pady=(9, 0), sticky="w")
        self.device_name_label = ctk.CTkLabel(card, text="设备：无", font=F(10), text_color=MUTED, anchor="e")
        self.device_name_label.grid(row=0, column=2, padx=(8, 14), pady=(9, 0), sticky="e")
        self.hint_label = ctk.CTkLabel(card, text="点「扫描设备」，选中手表后连接", font=F(10), text_color=MUTED,
                                       anchor="w", wraplength=320, justify="left")
        self.hint_label.grid(row=1, column=0, columnspan=3, padx=(14, 14), sticky="we")

        self.big_label = ctk.CTkLabel(card, text="--", font=NUM(38), text_color=MUTED)
        self.big_label.grid(row=2, column=0, columnspan=3)
        ctk.CTkLabel(card, text="BPM", font=F(10), text_color=MUTED).grid(row=3, column=0, columnspan=3)
        self.chart_frame = ctk.CTkFrame(card, fg_color="transparent", height=34)
        self.chart_frame.grid(row=4, column=0, columnspan=3, padx=(14, 14), pady=(2, 8), sticky="nsew")
        self.chart = Sparkline(self.chart_frame)
        self.chart.pack(fill="both", expand=True)
        card.grid_columnconfigure(1, weight=1)

        # 设备连接
        ctk.CTkLabel(self, text="设备", font=F(12, "bold"), text_color=TEXT, anchor="w").grid(row=2, column=0, sticky="w", padx=18, pady=(0, 4))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=3, column=0, sticky="ew", padx=14)
        self.scan_button = ctk.CTkButton(row, text="扫描设备", width=80, height=32, corner_radius=9,
                                         fg_color=CARD2, hover_color=CARD2_HOVER, border_width=1,
                                         border_color=LINE, text_color=TEXT, font=F(12),
                                         command=self._start_scan)
        self.scan_button.pack(side="left", padx=(0, 8))
        self.device_combo = ctk.CTkComboBox(row, values=["点击左侧扫描设备"], state="readonly", height=32,
                                            corner_radius=9, fg_color="#17171C", border_color=LINE,
                                            text_color=TEXT, text_color_disabled=MUTED, button_color=ACCENT,
                                            button_hover_color=ACCENT_HOVER, dropdown_fg_color=CARD,
                                            dropdown_hover_color=CARD2, dropdown_text_color=TEXT,
                                            font=F(12), command=lambda v: self._on_combo())
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.set("点击左侧扫描设备")
        self.connect_button = ctk.CTkButton(self, text="连接设备", height=36, corner_radius=9, font=F(12, "bold"),
                                            fg_color=ACCENT, hover_color=ACCENT_HOVER, state="disabled",
                                            command=self._on_connect_button)
        self.connect_button.grid(row=4, column=0, sticky="ew", padx=14, pady=(8, 2))
        self.autoconnect_var = ctk.BooleanVar(value=bool(self.cfg.get("autoconnect", True)))
        ctk.CTkCheckBox(self, text="下次启动自动连接上次的设备", variable=self.autoconnect_var,
                        command=self._save_autoconnect, font=F(11), text_color=MUTED,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, checkmark_color="#FFFFFF",
                        border_color="#5A5A68", checkbox_height=16, checkbox_width=16).grid(row=5, column=0, pady=(2, 8))

        # 标签页
        self.tabs = ctk.CTkTabview(self, width=388, height=196, corner_radius=12, fg_color=CARD,
                                   segmented_button_selected_color=CARD2,
                                   segmented_button_selected_hover_color=CARD2_HOVER,
                                   segmented_button_unselected_color=CARD,
                                   segmented_button_unselected_hover_color="#26262D",
                                   segmented_button_fg_color=TEXT, text_color=MUTED)
        self.tabs.grid(row=6, column=0, sticky="ew", padx=14, pady=(0, 6))
        for name in ("悬浮窗", "远程分享", "关于"):
            self.tabs.add(name)
        self._build_hud_tab(self.tabs.tab("悬浮窗"))
        self._build_share_tab(self.tabs.tab("远程分享"))
        self._build_about_tab(self.tabs.tab("关于"))

        ctk.CTkLabel(self, text="手表需停留在心率页面 · 断线会自动重连", font=F(10), text_color=MUTED).grid(row=7, column=0, pady=(0, 8))
        self._tighten_labels()
        self._fit_window()

    def _tighten_labels(self):
        """CTkLabel 默认高 28（逻辑像素），小字号文字会白占一行高度，这里压到 18。"""
        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, ctk.CTkLabel):
                    try:
                        f = c.cget("font")
                        size = int(f.cget("size")) if hasattr(f, "cget") else 0
                        if 0 < size <= 12 and not c.cget("image"):
                            c.configure(height=18)
                    except Exception:
                        pass
                walk(c)
        walk(self)

    def _fit_window(self):
        """三个标签页等高；窗口贴合屏幕可用区域，最小尺寸不会超出屏幕。

        customtkinter 的 geometry()/minsize() 收的是逻辑像素，winfo_* 与
        GetSystemMetrics 返回的是物理像素，这里统一按 D 换算；否则在 125%/150%
        缩放的屏幕上，窗口会比算出来的尺寸再放大一倍，永远显示不全。
        """
        try:
            D = float(self._get_window_scaling()) or 1.0
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            max_w = max(int(392 * D), sw - 60)
            max_h = max(int(480 * D), sh - 48)                  # 留出任务栏和边距
            req = 0
            for n in ("悬浮窗", "远程分享", "关于"):     # 逐个切换，量出内容最多的那个标签页需要的高度
                self.tabs.set(n)
                self.update_idletasks()
                req = max(req, self.tabs.winfo_reqheight())
            self.tabs.set("悬浮窗")
            self.tabs.configure(height=max(150, int(math.ceil(req / D))))   # 传逻辑像素
            self.update_idletasks()
            self.tabs.grid_propagate(False)       # 高度只由这里决定，切换标签页时窗口不再跳动
            # set() 会在 100ms 后隐藏其它标签页，上面的连续切换会把当前页也隐藏掉，这里再显示一次
            self._restore_tab = "悬浮窗"
            self.after(200, self._restore_current_tab)
            self.chart.configure(height=int(28 * D))    # 折线图高度随系统缩放变化
            self.update_idletasks()
            nat_w, nat_h = self.winfo_reqwidth(), self.winfo_reqheight()
            w = min(max(nat_w, int(392 * D)), max_w)
            h = min(max(nat_h, int(480 * D)), max_h)
            self.minsize(int(min(int(392 * D), w) / D), int(max(int(430 * D), min(nat_h - 96, max_h)) / D))
            vx, vy, vw, vh = virtual_screen()                   # 多显示器时按整个虚拟桌面计算
            x, y = self.cfg.get("win_x"), self.cfg.get("win_y")
            if x is None or y is None:
                x, y = (sw - w) // 2, max(0, (sh - h) // 2 - 30)
            elif not (vx - w + 140 <= int(x) <= vx + vw - 140 and vy <= int(y) <= vy + vh - 100):
                x, y = vx + 60, vy + 60                  # 上次的位置已不在任何屏幕上（如拔掉了外接显示器）
            # 记住的尺寸也不能超过当前屏幕，否则换了显示器就显示不全
            w = min(max(int(self.cfg.get("win_w") or w), int(392 * D)), max_w)
            h = min(max(int(self.cfg.get("win_h") or h), int(480 * D)), max_h)
            self.geometry(f"{round(w / D)}x{round(h / D)}+{int(x)}+{int(y)}")
            if self.cfg.get("win_max"):
                self.state("zoomed")
        except Exception:
            log_exception("FIT-WINDOW", traceback.format_exc())

    def _restore_current_tab(self):
        if not self._closing:
            try:
                self.tabs.set(self._restore_tab)
            except tk.TclError:
                pass

    def _build_hud_tab(self, tab):
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(6, 2))
        self.hud_var = ctk.BooleanVar(value=bool(self.cfg.get("hud_visible", True)))
        ctk.CTkSwitch(top, text="显示悬浮窗", variable=self.hud_var, command=self._toggle_hud, font=F(12),
                      text_color=TEXT, progress_color=ACCENT, button_color="#FFFFFF",
                      button_hover_color="#E8E8EE", fg_color=TRACK).pack(side="left")
        self.click_var = ctk.BooleanVar(value=bool(self.cfg.get("click_through", False)))
        ctk.CTkSwitch(top, text="鼠标穿透（游戏用）", variable=self.click_var,
                      command=self._toggle_click_through, font=F(12), text_color=TEXT, progress_color=ACCENT,
                      button_color="#FFFFFF", button_hover_color="#E8E8EE", fg_color=TRACK).pack(side="right")
        ctk.CTkLabel(tab, text="拖动移动 · 滚轮缩放 · 右键隐藏", font=F(10), text_color=MUTED, anchor="w").pack(
            fill="x", padx=12)

        size_row = ctk.CTkFrame(tab, fg_color="transparent")
        size_row.pack(fill="x", padx=12, pady=(6, 0))
        ctk.CTkLabel(size_row, text="字号", font=F(12), text_color=TEXT).pack(side="left")
        self.size_value = ctk.CTkLabel(size_row, text=str(int(self.cfg.get("size", 60))), font=F(11), text_color=MUTED, width=30)
        self.size_value.pack(side="right")
        self.size_slider = ctk.CTkSlider(size_row, from_=30, to=150, number_of_steps=120, height=16,
                                         progress_color=ACCENT, button_color="#FFFFFF",
                                         button_hover_color="#E8E8EE", fg_color=TRACK,
                                         command=self._on_size_change)
        self.size_slider.set(int(self.cfg.get("size", 60)))
        self.size_slider.pack(side="left", fill="x", expand=True, padx=(10, 8))
        self.size_slider.bind("<ButtonRelease-1>", lambda e: self.schedule_save())

        color_row = ctk.CTkFrame(tab, fg_color="transparent")
        color_row.pack(fill="x", padx=12, pady=(6, 2))
        ctk.CTkLabel(color_row, text="固定颜色", font=F(12), text_color=TEXT).pack(side="left")
        self.color_entry = ctk.CTkEntry(color_row, placeholder_text="留空 = 按心率区间自动变色", height=28,
                                        corner_radius=8, fg_color="#17171C", border_color=LINE,
                                        text_color=TEXT, placeholder_text_color="#6A6A76", font=F(11))
        if self.cfg.get("color"):
            self.color_entry.insert(0, self.cfg["color"])
        self.color_entry.pack(side="left", fill="x", expand=True, padx=(8, 6))
        self.color_entry.bind("<Return>", lambda e: self._apply_color())
        ctk.CTkButton(color_row, text="应用", width=48, height=28, corner_radius=8, font=F(11),
                      fg_color=CARD2, hover_color=CARD2_HOVER, border_width=1, border_color=LINE,
                      text_color=TEXT, command=self._apply_color).pack(side="right")

        legend = ctk.CTkFrame(tab, fg_color="transparent")
        legend.pack(fill="x", padx=12, pady=(2, 0))
        for col, txt in ((OK, "＜100 轻松"), (WARN, "100–120 燃脂"), (ORANGE, "120–140 有氧"), (DANGER, "＞140 极限")):
            ctk.CTkLabel(legend, text="●", font=("Arial", 11), text_color=col).pack(side="left", padx=(0, 3))
            ctk.CTkLabel(legend, text=txt, font=F(10), text_color=MUTED).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(tab, text="悬浮窗预览", font=F(10), text_color=MUTED, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        self.preview_label = ctk.CTkLabel(tab, text="--", font=NUM(28), text_color=MUTED, height=38)
        self.preview_label.pack(fill="x", padx=12)

    def _build_share_tab(self, tab):
        self.web_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(tab, text="Web 服务（同一网络 / IPv6 直接访问）", variable=self.web_var,
                      command=self._toggle_web, font=F(12), text_color=TEXT, progress_color=ACCENT,
                      button_color="#FFFFFF", button_hover_color="#E8E8EE", fg_color=TRACK).pack(
            anchor="w", padx=12, pady=(6, 2))
        self._share_row(tab, "内网", "ipv4_entry", "ipv4_copy")
        self._share_row(tab, "IPv6", "ipv6_entry", "ipv6_copy")
        self.mqtt_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(tab, text="MQTT 云同步（网页观看端 / MC 服务器）", variable=self.mqtt_var,
                      command=self._toggle_mqtt, font=F(12), text_color=TEXT, progress_color=ACCENT,
                      button_color="#FFFFFF", button_hover_color="#E8E8EE", fg_color=TRACK).pack(
            anchor="w", padx=12, pady=(6, 2))
        trow = ctk.CTkFrame(tab, fg_color="transparent")
        trow.pack(fill="x", padx=12, pady=(2, 0))
        ctk.CTkLabel(trow, text="频道", font=F(11), text_color=MUTED).pack(side="left", padx=(0, 6))
        self.topic_entry = ctk.CTkEntry(trow, placeholder_text="MQTT 频道", height=28, corner_radius=8,
                                        fg_color="#17171C", border_color=LINE, text_color=TEXT, font=F(11))
        self.topic_entry.insert(0, self.cfg.get("topic", DEFAULT_TOPIC))
        self.topic_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.topic_entry.bind("<Return>", lambda e: self._apply_topic())
        ctk.CTkButton(trow, text="应用", width=48, height=28, corner_radius=8, font=F(11), fg_color=CARD2,
                      hover_color=CARD2_HOVER, border_width=1, border_color=LINE, text_color=TEXT,
                      command=self._apply_topic).pack(side="right")
        brow = ctk.CTkFrame(tab, fg_color="transparent")
        brow.pack(fill="x", padx=12, pady=(6, 0))
        self.viewer_btn = ctk.CTkButton(brow, text="复制网页观看链接", height=28, corner_radius=8, font=F(11),
                                        fg_color=CARD2, hover_color=CARD2_HOVER, border_width=1,
                                        border_color=LINE, text_color=TEXT, command=self._copy_viewer)
        self.viewer_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(brow, text="打开观看页", width=88, height=28, corner_radius=8, font=F(11), fg_color=CARD2,
                      hover_color=CARD2_HOVER, border_width=1, border_color=LINE, text_color=TEXT,
                      command=self._open_viewer).pack(side="right")
        ctk.CTkLabel(tab, text="首次开启请在防火墙弹窗勾选专用 + 公用网络（端口 8088）", font=F(10),
                     text_color=MUTED, anchor="w").pack(fill="x", padx=12, pady=(4, 0))

    def _share_row(self, tab, tag, entry_attr, btn_attr):
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(2, 0))
        ctk.CTkLabel(row, text=tag, font=F(11), text_color=MUTED, width=38, anchor="w").pack(side="left", padx=(0, 6))
        entry = ctk.CTkEntry(row, placeholder_text="服务未开启", height=26, corner_radius=8, fg_color="#17171C",
                             border_color=LINE, text_color=TEXT, placeholder_text_color="#6A6A76", font=F(11))
        entry.configure(state="readonly")
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        btn = ctk.CTkButton(row, text="复制", width=48, height=26, corner_radius=8, font=F(11), fg_color=CARD2,
                            hover_color=CARD2_HOVER, border_width=1, border_color=LINE, text_color=TEXT,
                            state="disabled", command=lambda: self._copy_from(entry, btn))
        btn.pack(side="right")
        setattr(self, entry_attr, entry)
        setattr(self, btn_attr, btn)

    def _build_about_tab(self, tab):
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(10, 2))
        try:
            logo = ctk.CTkImage(Image.open(ICON_PNG), size=(40, 40))
            ctk.CTkLabel(row, image=logo, text="").pack(side="left", padx=(0, 10))
        except Exception:
            pass
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(col, text=APP_NAME + "  v" + APP_VERSION, font=F(14, "bold"), text_color=TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text="用蓝牙读取手表心率，显示在桌面悬浮窗、\n手机网页和 Minecraft 计分板。", font=F(11),
                     text_color=MUTED, anchor="w", justify="left").pack(anchor="w")
        links = ctk.CTkFrame(tab, fg_color="transparent")
        links.pack(fill="x", padx=12, pady=(10, 0))
        for text, url in (("项目主页", REPO_URL), ("使用教程", REPO_URL + "#readme"),
                          ("问题反馈", REPO_URL + "/issues")):
            ctk.CTkButton(links, text=text, height=28, corner_radius=8, font=F(11), fg_color=CARD2,
                          hover_color=CARD2_HOVER, border_width=1, border_color=LINE, text_color=TEXT,
                          command=lambda u=url: webbrowser.open(u)).pack(side="left", fill="x", expand=True, padx=3)
        ctk.CTkLabel(tab, text="MIT License · 非医疗设备，数据仅供参考", font=F(10), text_color=MUTED).pack(pady=(8, 0))

    # ---------- 通用交互 ----------
    def _set_entry(self, entry, text):
        entry.configure(state="normal")
        entry.delete(0, "end")
        if text:
            entry.insert(0, text)
        entry.configure(state="readonly")

    def _copy_from(self, entry, btn):
        text = entry.get()
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        btn.configure(text="已复制")
        self.after(1500, lambda: btn.configure(text="复制"))

    def schedule_save(self):
        if self._save_job:
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.after(600, self._save_now)

    def _save_now(self):
        self._save_job = None
        save_cfg(self.cfg)

    def _save_autoconnect(self):
        self.cfg["autoconnect"] = bool(self.autoconnect_var.get())
        self.schedule_save()

    # ---------- HUD ----------
    def set_size(self, size):
        size = int(size)
        self.cfg["size"] = size
        self.size_slider.set(size)
        self.size_value.configure(text=str(size))
        self.schedule_save()

    def set_hud_visible(self, visible):
        self.cfg["hud_visible"] = bool(visible)
        self.hud_var.set(bool(visible))
        try:
            if visible:
                self.hr_widget.deiconify()
            else:
                self.hr_widget.withdraw()
        except tk.TclError:
            pass
        self.schedule_save()

    def _toggle_hud(self):
        self.set_hud_visible(self.hud_var.get())

    def _toggle_click_through(self):
        self.cfg["click_through"] = bool(self.click_var.get())
        try:
            self.hr_widget.set_click_through(self.cfg["click_through"])
        except tk.TclError:
            pass
        self.schedule_save()

    def _on_size_change(self, value):
        self.cfg["size"] = int(value)
        self.size_value.configure(text=str(int(value)))

    def _apply_color(self):
        val = self.color_entry.get().strip()
        if val and not re.fullmatch(r"#[0-9a-fA-F]{6}", val):
            self.hint_label.configure(text="颜色格式应为 #RRGGBB，例如 #00FF00", text_color=ORANGE)
            return
        self.cfg["color"] = val
        self.schedule_save()

    # ---------- Web / MQTT ----------
    def _get_global_ipv6(self):
        try:
            info = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6)
            candidates = []
            for item in info:
                ip = item[4][0].split("%")[0]
                if not ip.startswith("fe80") and ip != "::1":
                    candidates.append(ip)
            for ip in candidates:
                if ip.startswith("2"):
                    return ip
            return candidates[0] if candidates else None
        except Exception:
            return None

    def _get_local_ipv4(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"

    def _toggle_web(self):
        if self._closing:
            return
        if self.web_var.get():
            if WEB.start():
                self._set_entry(self.ipv4_entry, f"http://{self._get_local_ipv4()}:{WEB_PORT}")
                self.ipv4_copy.configure(state="normal")
                v6 = self._get_global_ipv6()
                if v6:
                    self._set_entry(self.ipv6_entry, f"http://[{v6}]:{WEB_PORT}")
                    self.ipv6_copy.configure(state="normal")
                else:
                    self._set_entry(self.ipv6_entry, "")
                    self.ipv6_copy.configure(state="disabled")
            else:
                self.web_var.set(False)
                self.hint_label.configure(text=f"Web 服务启动失败：端口 {WEB_PORT} 被其他程序占用", text_color=ORANGE)
        else:
            WEB.stop()
            for e in (self.ipv4_entry, self.ipv6_entry):
                self._set_entry(e, "")
            self.ipv4_copy.configure(state="disabled")
            self.ipv6_copy.configure(state="disabled")
        self.cfg["web"] = bool(self.web_var.get())
        self.schedule_save()

    def _toggle_mqtt(self):
        if self._closing:
            return
        if self.mqtt_var.get():
            topic = self.topic_entry.get().strip() if hasattr(self, "topic_entry") else ""
            MQTT_SYNC.start(topic or DEFAULT_TOPIC)
        else:
            MQTT_SYNC.stop()
        self.cfg["mqtt"] = bool(self.mqtt_var.get())
        self.schedule_save()

    def _apply_topic(self):
        topic = self.topic_entry.get().strip() or DEFAULT_TOPIC
        self.cfg["topic"] = topic
        if MQTT_SYNC.client:
            MQTT_SYNC.stop()
            MQTT_SYNC.start(topic)
        self.schedule_save()

    def _viewer_url(self):
        topic = self.topic_entry.get().strip() or DEFAULT_TOPIC
        return f"{PAGES_VIEWER}?topic={quote(topic, safe='')}"

    def _copy_viewer(self):
        url = self._viewer_url()
        self.clipboard_clear()
        self.clipboard_append(url)
        self.viewer_btn.configure(text="已复制")
        self.after(1500, lambda: self.viewer_btn.configure(text="复制网页观看链接"))

    def _open_viewer(self):
        webbrowser.open(self._viewer_url())

    # ---------- BLE 操作 ----------
    def _remember_last_device(self):
        label = f"{self.cfg.get('last_name') or '上次设备'} ({self.cfg['last_address']})"
        self.device_list[label] = self.cfg["last_address"]
        self.device_combo.configure(values=list(self.device_list.keys()), state="readonly")
        self.device_combo.set(label)
        self.connect_button.configure(state="normal")

    def _on_combo(self):
        if not self._target_addr:
            self.connect_button.configure(state="normal")

    def _start_scan(self):
        self.scan_button.configure(state="disabled", text="扫描中…")
        BLE.send("scan")

    def _on_connect_button(self):
        if self._target_addr:          # 已连接 / 连接中 -> 断开
            BLE.send("disconnect")
            self._target_addr = None
            self._target_name = None
            return
        self._start_connect()

    def _start_connect(self):
        label = self.device_combo.get()
        addr = self.device_list.get(label)
        if not addr:
            self.hint_label.configure(text="请先扫描并选择手表", text_color=ORANGE)
            return
        self._target_addr = addr
        self._target_name = label.rsplit(" (", 1)[0]
        self.cfg["last_address"] = addr
        self.cfg["last_name"] = self._target_name
        self.schedule_save()
        self._apply_phase("connecting", "")
        BLE.send("connect", addr, self._target_name)

    # ---------- UI 主循环（事件驱动，仅变化时重绘） ----------
    def _ui_tick(self):
        if self._closing:
            return
        try:
            self._drain_events()
            self._refresh_live()
        except tk.TclError:
            return                              # 窗口已销毁
        except Exception:
            log_exception("UI-TICK", traceback.format_exc())
        self._tick_job = self.after(150, self._ui_tick)

    def _drain_events(self):
        try:
            while True:
                ev = EVENT_Q.get_nowait()
                kind = ev[0]
                if kind == "phase":
                    self._apply_phase(ev[1], ev[2])
                elif kind == "scan_done":
                    self._on_scan_done(ev[1])
                elif kind == "error":
                    self._last_error = ev[1]
        except queue.Empty:
            pass

    def _refresh_live(self):
        s = snapshot()
        hr = live_hr(s)
        color = self.cfg.get("color") or zone_color(hr)

        if not self._hud_gone:
            try:
                self.hr_widget.refresh(hr, color, self.cfg.get("size", 60))
            except tk.TclError:
                self._hud_gone = True
                self.cfg["hud_visible"] = False
                self.hud_var.set(False)
                self.schedule_save()

        big = (str(hr) if hr > 0 else "--", color if hr > 0 else MUTED)
        if big != self._big_cache:
            self._big_cache = big
            self.big_label.configure(text=big[0], text_color=big[1])
            self.preview_label.configure(text=big[0], text_color=big[1])

        if self._hist_seen != HISTORY_VER[0]:
            self._hist_seen = HISTORY_VER[0]
            self.chart.redraw(color if hr > 0 else ACCENT)

        # 状态文字
        phase = self._phase
        if phase == "connected":
            if hr > 0:
                dot, text, hint, hcol = OK, "已连接", "", MUTED
            else:
                dot, text = WARN, "已连接 · 等待心率数据"
                hint, hcol = "把手表切到心率页面，或抬起手腕点亮屏幕", MUTED
        elif phase == "connecting":
            dot, text, hint, hcol = WARN, "正在连接…", self._last_error or "请保持手表在电脑附近", MUTED
        elif phase == "reconnecting":
            dot, text = ORANGE, "断线重连中"
            hint, hcol = self._last_error or self._phase_detail, ORANGE
        elif phase == "scanning":
            dot, text, hint, hcol = WARN, "正在扫描…", "正在查找附近的心率设备（约 5 秒）", MUTED
        else:
            dot, text = DANGER, "未连接"
            hint, hcol = self._last_error or "点「扫描设备」，选中手表后连接", MUTED
        name = s.get("name") or self._target_name or ""
        device = "设备：" + name if name else "设备：无"
        key = (dot, text, hint, hcol, device)
        if key != self._status_cache:
            self._status_cache = key
            self.status_dot.configure(text_color=dot)
            self.conn_label.configure(text=text)
            self.hint_label.configure(text=hint, text_color=hcol)
            self.device_name_label.configure(text=device)

    def _apply_phase(self, phase, detail):
        if phase not in ("idle", "scanning") or self._phase not in ("connected", "connecting", "reconnecting"):
            self._phase = phase
            self._phase_detail = detail
        if phase == "connected":
            self._last_error = ""
            self.connect_button.configure(text="断开连接", fg_color=DANGER, hover_color="#B83A2C", state="normal")
            self.scan_button.configure(state="normal", text="扫描设备")
        elif phase == "idle":
            self._target_addr = None
            self._target_name = None
            self.connect_button.configure(text="连接设备", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                          state="normal" if self.device_list else "disabled")

    def _on_scan_done(self, found):
        for k, v in found.items():
            self.device_list.setdefault(k, v)
        if found:
            self.device_combo.configure(values=list(self.device_list.keys()), state="readonly")
            if not self._target_addr:
                self.device_combo.set(next(iter(found)))
                self.connect_button.configure(state="normal")
            self._last_error = ""
        else:
            self.device_combo.configure(state="readonly")
            self.device_combo.set("未找到设备，请点亮手表后再扫")
            if not self._target_addr:
                self.connect_button.configure(state="disabled")
        self.scan_button.configure(state="normal", text="扫描设备")
        if not self._target_addr:
            self._phase = "idle"

    # ---------- 演示 / 截图 ----------
    def _start_demo(self):
        def run():
            t0 = time.time()
            while not self._closing:
                t = time.time() - t0
                hr = int(86 + 30 * math.sin(t * 0.8) + 7 * math.sin(t * 2.6))
                push_hr(hr, connected=True, name="iQOO WATCH GT")
                time.sleep(0.4)
        threading.Thread(target=run, daemon=True).start()
        for i in range(HISTORY_LEN):                       # 预填趋势图
            t = i * 0.4 - HISTORY_LEN * 0.4
            push_hr(int(86 + 30 * math.sin(t * 0.8) + 7 * math.sin(t * 2.6)))
        label = "iQOO WATCH GT (AA:BB:CC:DD:EE:FF)"
        self.device_list[label] = "AA:BB:CC:DD:EE:FF"
        self.device_combo.configure(values=[label], state="readonly")
        self.device_combo.set(label)
        self._apply_phase("connected", "iQOO WATCH GT")

    def _win_rect(self, win):
        u = ctypes.windll.user32
        hwnd = u.GetParent(win.winfo_id())
        r = (ctypes.c_long * 4)()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        return r[0], r[1], r[2], r[3]

    def _print_window(self):
        """用 PrintWindow 直接抓取主窗口内容，不受其他窗口遮挡影响。"""
        try:
            from PIL import Image

            class BMI(ctypes.Structure):
                _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                            ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                            ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                            ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                            ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]

            u, g = ctypes.windll.user32, ctypes.windll.gdi32
            vp = ctypes.c_void_p
            u.GetParent.restype = vp
            u.GetWindowDC.restype = vp
            g.CreateCompatibleDC.restype = vp
            g.CreateCompatibleBitmap.restype = vp
            g.SelectObject.restype = vp
            for fn in (u.GetParent, u.GetWindowDC, g.CreateCompatibleDC, g.DeleteObject, g.DeleteDC):
                fn.argtypes = [vp]
            for fn in (u.ReleaseDC, g.SelectObject):
                fn.argtypes = [vp, vp]
            u.GetParent.argtypes = [vp]
            u.PrintWindow.argtypes = [vp, vp, ctypes.c_uint]
            g.CreateCompatibleBitmap.argtypes = [vp, ctypes.c_int, ctypes.c_int]
            g.GetDIBits.argtypes = [vp, vp, ctypes.c_uint, ctypes.c_uint, vp, ctypes.POINTER(BMI), ctypes.c_uint]
            hwnd = u.GetParent(self.winfo_id())
            x1, y1, x2, y2 = self._win_rect(self)
            w, h = x2 - x1, y2 - y1
            hdc = u.GetWindowDC(hwnd)
            mdc = g.CreateCompatibleDC(hdc)
            bmp = g.CreateCompatibleBitmap(hdc, w, h)
            old = g.SelectObject(mdc, bmp)
            u.PrintWindow(hwnd, mdc, 2)
            bmi = BMI()
            bmi.biSize, bmi.biWidth, bmi.biHeight = 40, w, -h
            bmi.biPlanes, bmi.biBitCount = 1, 32
            buf = ctypes.create_string_buffer(w * h * 4)
            g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
            g.SelectObject(mdc, old)
            g.DeleteObject(bmp)
            g.DeleteDC(mdc)
            u.ReleaseDC(hwnd, hdc)
            img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).copy()
            if sum(img.convert("L").getextrema()) == 0:      # 全黑说明抓取失败
                return None
            return img
        except Exception:
            log_exception("SHOT-PRINTWINDOW", traceback.format_exc())
            return None
    def _grab_window(self, path):
        """截图用：主窗口置顶截取，去掉系统隐形边框并圆角，再与悬浮窗合成到渐变背景上。"""
        try:
            from PIL import Image, ImageDraw, ImageGrab
            self.update_idletasks()
            shot = self._print_window()
            if shot is None:
                x1, y1, x2, y2 = self._win_rect(self)
                shot = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
            shot = shot.convert("RGBA")
            b = round(7 * float(self.tk.call("tk", "scaling")) / (96 / 72))
            shot = shot.crop((b, 0, shot.width - b, shot.height - b))
            rad = round(12 * shot.width / 420)
            mask = Image.new("L", shot.size, 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, shot.width - 1, shot.height - 1), radius=rad, fill=255)
            shot.putalpha(mask)
            pad, gap, top = round(26 * shot.width / 420), round(34 * shot.width / 420), round(110 * shot.width / 420)
            s = snapshot()
            hr = live_hr(s)
            hud = self.hr_widget.render(str(hr) if hr > 0 else "---",
                                        self.cfg.get("color") or zone_color(hr) if hr > 0 else "#969696",
                                        int(self.cfg.get("size", 60)))
            W = pad * 2 + shot.width + gap + hud.width
            H = max(shot.height, top + hud.height) + pad * 2
            img = Image.new("RGBA", (W, H))
            d = ImageDraw.Draw(img)
            c1, c2 = (31, 36, 50), (74, 34, 47)
            for i in range(H):
                t = i / max(1, H - 1)
                d.line((0, i, W, i), fill=tuple(int(a + (b - a) * t) for a, b in zip(c1, c2)))
            img.alpha_composite(shot, (pad, pad))
            img.alpha_composite(hud, (pad + shot.width + gap, pad + top))
            img.convert("RGB").save(path, optimize=True)
        except Exception:
            log_exception("SHOT", traceback.format_exc())
        self._on_closing()
    # ---------- 退出 ----------
    def _on_closing(self):
        if self._closing:
            return
        self._closing = True
        try:
            self.cfg["hud_x"], self.cfg["hud_y"] = self.hr_widget.winfo_x(), self.hr_widget.winfo_y()
        except tk.TclError:
            pass
        try:                                    # 记住窗口大小和位置（最大化时不覆盖）
            st = self.state()
            if st == "normal":
                self.cfg.update(win_w=self.winfo_width(), win_h=self.winfo_height(),
                                win_x=self.winfo_x(), win_y=self.winfo_y())
            self.cfg["win_max"] = (st == "zoomed")
        except tk.TclError:
            pass
        save_cfg(self.cfg)
        try:
            MQTT_SYNC.publish(0)
        except Exception:
            pass
        BLE.quit()
        MQTT_SYNC.stop()
        WEB.stop()
        try:
            self.hr_widget.destroy()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    install_crash_log()
    if not acquire_single_instance():
        sys.exit(0)
    set_app_user_model_id()
    ctk.set_appearance_mode("Dark")
    app = HRControlApp()
    app.mainloop()
    # 后台 WinRT 线程在解释器退出阶段偶发崩溃，这里直接结束进程，避免“退出时报错”
    os._exit(0)
