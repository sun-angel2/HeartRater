# -*- coding: utf-8 -*-
"""
HeartRater 心率助手 v4.2
- 桌面 HUD 悬浮窗（纯数字、拖动、滚轮缩放、右键隐藏、位置记忆）
- BLE 心率设备：按心率服务过滤扫描、断线指数退避自动重连、启动自动连接上次设备
- Web 服务：IPv4/IPv6 双栈、可真实启停
- MQTT 云同步：桌面心率直推网页观看端（与 sender.html 同一链路）
- 设置持久化：hr_config.json
"""
import asyncio
import json
import os
import queue
import re
import struct
import sys
import threading
import time
import socket
import uuid

import customtkinter as ctk
from flask import Flask, jsonify, render_template_string
from werkzeug.serving import make_server
from bleak import BleakClient, BleakScanner
import paho.mqtt.client as mqtt

# ---------------- 常量 ----------------
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_CHAR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
WEB_PORT = 8088
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
DEFAULT_TOPIC = "iqoo_watch_share/hr_data"
PAGES_VIEWER = "https://sun-angel2.github.io/HeartRater/index.html"
STALE_SEC = 6          # 超过该秒数没收到新心率视为离线
NAME_HINTS = ("iqoo", "watch", "band", "heart", "amazfit", "garmin", "fitbit", "huawei", "honor")
SMOKE = "--smoke" in sys.argv   # 冒烟测试：启动 1.5s 后自动退出

BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "hr_config.json")

DEFAULT_CFG = {
    "size": 60, "color": "", "hud_visible": True, "hud_x": None, "hud_y": None,
    "web": False, "mqtt": False, "topic": DEFAULT_TOPIC,
    "last_address": "", "last_name": "", "autoconnect": True,
}


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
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


# ---------------- 共享状态（BLE 线程写，UI 线程读） ----------------
STATE = {"hr": 0, "ts": 0.0, "connected": False, "name": ""}
STATE_LOCK = threading.Lock()
EVENT_Q = queue.Queue()          # 后台线程 -> UI 线程的事件队列


def fresh_hr():
    with STATE_LOCK:
        if STATE["connected"] and time.time() - STATE["ts"] <= STALE_SEC:
            return STATE["hr"]
    return 0


def zone_color(hr):
    if hr < 100:
        return "#2ECC71"
    if hr < 120:
        return "#F1C40F"
    if hr < 140:
        return "#E67E22"
    return "#E74C3C"


# ---------------- Web 服务（可真实启停，IPv4+IPv6 双栈） ----------------
flask_app = Flask(__name__)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>HeartRater 实时心率</title>
<style>
  body { background:#000; color:#fff; font-family:'Segoe UI',sans-serif; display:flex;
         flex-direction:column; align-items:center; justify-content:center; height:100vh; margin:0; overflow:hidden; }
  #heart { font-size:96px; color:#ff3b30; margin-bottom:16px; }
  #hr { font-size:84px; font-weight:bold; color:#2ECC71; min-width:160px; text-align:center; }
  .label { font-size:20px; color:#888; margin-top:-8px; }
  .footer { position:fixed; bottom:10px; font-size:12px; color:#444; }
  .beating { animation: heartbeat var(--beat,1s) ease-in-out infinite; }
  @keyframes heartbeat {
    0%,100% { transform:scale(1); } 15% { transform:scale(1.25); }
    30% { transform:scale(1); } 45% { transform:scale(1.12); } 60% { transform:scale(1); }
  }
</style>
</head>
<body>
  <div id="heart">❤️</div>
  <div id="hr">--</div>
  <div class="label">BPM</div>
  <div class="footer" id="foot">Real-time Heart Rate</div>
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
        hrEl.textContent = '--'; hrEl.style.color = 'grey';
        heart.classList.remove('beating');
      }
    } catch (e) {
      hrEl.textContent = '--'; hrEl.style.color = 'grey';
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
    with STATE_LOCK:
        return jsonify(hr=fresh_hr(), connected=STATE["connected"],
                       ts=STATE["ts"], device=STATE["name"])


class WebManager:
    """IPv4 与 IPv6 各起一个 werkzeug 服务，关闭时真正 shutdown。"""

    def __init__(self):
        self.servers = []
        self.threads = []

    @property
    def running(self):
        return bool(self.servers)

    def start(self):
        if self.running:
            return True
        # 先试 IPv6（Windows 默认 v6only，若系统双栈则 v4 绑定会失败，属正常）
        for host in ("::", "0.0.0.0"):
            try:
                srv = make_server(host, WEB_PORT, flask_app, threaded=True)
            except OSError:
                continue
            self.servers.append(srv)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.threads.append(t)
        return self.running

    def stop(self):
        for srv in self.servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self.servers.clear()
        self.threads.clear()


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
        except Exception as e:
            EVENT_Q.put(("mqtt", False, str(e)))

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        self.online = (reason_code == 0)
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
        self.stop = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def send(self, *cmd):
        if self.loop and self.cmd_q is not None:
            self.loop.call_soon_threadsafe(self.cmd_q.put_nowait, cmd)

    def quit(self):
        if self.loop and self.stop is not None:
            self.loop.call_soon_threadsafe(self.stop.set)
            self.send("quit")
            if self.thread:
                self.thread.join(timeout=3.0)

    def _run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.cmd_q = asyncio.Queue()
        self.stop = asyncio.Event()
        try:
            self.loop.run_until_complete(self._main())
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

        while not self.stop.is_set():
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
                self._set_state(connected=False, hr=0)
                EVENT_Q.put(("phase", "idle", ""))
        await cancel_conn()

    async def _scan(self):
        EVENT_Q.put(("phase", "scanning", ""))
        found = {}
        try:
            devices = await BleakScanner.discover(timeout=5.0, return_adv=True)
            for addr, (dev, adv) in devices.items():
                name = dev.name or adv.local_name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                if HR_SERVICE_UUID in uuids or any(k in name.lower() for k in NAME_HINTS):
                    found[f"{name or '未知设备'} ({addr})"] = addr
        except Exception as e:
            EVENT_Q.put(("error", f"扫描失败: {e}"))
        EVENT_Q.put(("scan_done", found))

    def _set_state(self, **kw):
        with STATE_LOCK:
            STATE.update(kw)

    def _on_hr(self, sender, data):
        try:
            flags = data[0]
            hr = struct.unpack("<H", data[1:3])[0] if flags & 0x1 else struct.unpack("<B", data[1:2])[0]
        except Exception:
            return
        self._set_state(hr=hr, ts=time.time())
        EVENT_Q.put(("hr", hr))
        MQTT_SYNC.publish(hr)

    async def _connect_loop(self, addr, name):
        attempt = 0
        client = None
        try:
            while not self.stop.is_set():
                EVENT_Q.put(("phase", "connecting" if attempt == 0 else "reconnecting",
                             f"第{attempt + 1}次尝试"))
                try:
                    client = BleakClient(addr, timeout=15.0)
                    await client.connect()
                    if not client.is_connected:
                        raise ConnectionError("连接失败")
                    self._set_state(connected=True, name=name, hr=0, ts=0.0)
                    EVENT_Q.put(("phase", "connected", name))
                    attempt = 0
                    await client.start_notify(HR_CHAR_UUID, self._on_hr)
                    while client.is_connected and not self.stop.is_set():
                        await asyncio.sleep(0.5)
                    try:
                        if client.is_connected:
                            await client.stop_notify(HR_CHAR_UUID)
                    except Exception:
                        pass
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    EVENT_Q.put(("error", str(e)))
                finally:
                    if client:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                        client = None
                self._set_state(connected=False, hr=0)
                MQTT_SYNC.publish(0)
                if self.stop.is_set():
                    break
                attempt += 1
                delay = min(2 * (2 ** (attempt - 1)), 15)   # 2,4,8,15,15...
                EVENT_Q.put(("phase", "reconnecting", f"{delay}秒后重试"))
                await asyncio.sleep(delay)
        except asyncio.CancelledError:
            if client:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            self._set_state(connected=False, hr=0)
            MQTT_SYNC.publish(0)


BLE = BleWorker()


# ---------------- HUD 悬浮窗 ----------------
class HRWidget(ctk.CTkToplevel):
    def __init__(self, master, cfg):
        super().__init__(master)
        self.cfg = cfg
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.wm_attributes("-transparentcolor", "#000001")
        self.config(bg="#000001")
        self._cache = None
        self._save_job = None

        self.display_frame = ctk.CTkFrame(self, fg_color="#000001")
        self.display_frame.pack()
        self.label_hr = ctk.CTkLabel(self.display_frame, text="---",
                                     font=("Segoe UI", int(cfg["size"]), "bold"),
                                     text_color="#2ECC71", bg_color="#000001")
        self.label_hr.pack()

        for w in (self.display_frame, self.label_hr):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)
            w.bind("<ButtonRelease-1>", self._end_drag)
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<Button-3>", self._on_right_click)

        if cfg.get("hud_x") is not None and cfg.get("hud_y") is not None:
            self.geometry(f"+{int(cfg['hud_x'])}+{int(cfg['hud_y'])}")
        else:
            self.update_idletasks()
            self.geometry(f"+{self.winfo_screenwidth() - 240}+80")
        if not cfg.get("hud_visible", True):
            self.withdraw()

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

    def _on_right_click(self, e):
        self.master.set_hud_visible(False)

    def refresh(self, hr, color, size):
        """仅在内容变化时重绘，避免空转刷新。"""
        text = str(hr) if hr > 0 else "---"
        col = (color or zone_color(hr)) if hr > 0 else "grey"
        key = (text, col, int(size))
        if key == self._cache:
            return
        self._cache = key
        self.label_hr.configure(text=text, text_color=col,
                                font=("Segoe UI", int(size), "bold"))


# ---------------- 主控制面板 ----------------
class HRControlApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.title("HeartRater 心率助手 v4.2")
        self.geometry("380x780")
        self.minsize(360, 600)
        self._save_job = None
        self._phase_cache = None
        self._hud_key = None
        self._target_addr = None
        self._target_name = None
        self.device_list = {}

        self.hr_widget = HRWidget(self, self.cfg)
        self._setup_ui()
        BLE.start()
        self.protocol("WM_DELETE_WINDOW", self._on_closing)
        self.after(150, self._ui_tick)

        if not SMOKE:
            if self.cfg.get("web"):
                self.web_switch.select()
                self._toggle_web()
            if self.cfg.get("mqtt"):
                self.mqtt_switch.select()
                self._toggle_mqtt()
            if self.cfg.get("autoconnect") and self.cfg.get("last_address"):
                label = f"{self.cfg['last_name'] or '上次设备'} ({self.cfg['last_address']})"
                self.device_list[label] = self.cfg["last_address"]
                self.device_combo.configure(values=list(self.device_list.keys()))
                self.device_combo.set(label)
                self.after(400, self._start_connect)
        else:
            self.after(1500, self._on_closing)

    # ---------- UI ----------
    def _setup_ui(self):
        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)

        status = ctk.CTkFrame(body)
        status.pack(fill="x", padx=15, pady=(15, 8))
        self.status_dot = ctk.CTkLabel(status, text="●", font=("Arial", 20), text_color="red")
        self.status_dot.pack(side="left", padx=(10, 5))
        self.conn_label = ctk.CTkLabel(status, text="未连接", font=("Segoe UI", 14))
        self.conn_label.pack(side="left", fill="x", expand=True)
        self.device_name_label = ctk.CTkLabel(status, text="设备: 无", font=("Segoe UI", 11), text_color="gray")
        self.device_name_label.pack(side="right", padx=(5, 10))

        ctk.CTkLabel(body, text="设备连接", font=("Segoe UI", 16, "bold")).pack(pady=(8, 4))
        self.scan_button = ctk.CTkButton(body, text="扫描设备", command=self._start_scan)
        self.scan_button.pack(pady=4, padx=20, fill="x")
        self.device_combo = ctk.CTkComboBox(body, values=["请先扫描"], state="disabled")
        self.device_combo.pack(pady=4, padx=20, fill="x")
        self.connect_button = ctk.CTkButton(body, text="连接选中设备", command=self._on_connect_button,
                                            state="disabled", fg_color="#1f6aa5")
        self.connect_button.pack(pady=(4, 2), padx=20, fill="x")
        self.autoconnect_var = ctk.BooleanVar(value=bool(self.cfg.get("autoconnect", True)))
        ctk.CTkCheckBox(body, text="启动时自动连接上次设备", variable=self.autoconnect_var,
                        command=self._save_autoconnect, font=("Segoe UI", 12)).pack(pady=4)

        ctk.CTkFrame(body, height=2, fg_color="#444444").pack(fill="x", padx=20, pady=8)
        ctk.CTkLabel(body, text=f"远程访问 (端口 {WEB_PORT})", font=("Segoe UI", 16, "bold")).pack(pady=(4, 4))
        self.web_switch = ctk.CTkSwitch(body, text="Web 服务（局域网 / IPv6 直连）", command=self._toggle_web)
        self.web_switch.pack(pady=4)
        self.ipv4_entry = ctk.CTkEntry(body, placeholder_text="Web 服务未开启")
        self.ipv4_entry.pack(pady=3, padx=20, fill="x")
        self.ipv4_entry.configure(state="readonly")
        self.ipv4_copy = ctk.CTkButton(body, text="复制内网链接", command=lambda: self._copy(self.ipv4_entry),
                                       fg_color="gray", state="disabled")
        self.ipv4_copy.pack(pady=2)
        self.ipv6_entry = ctk.CTkEntry(body, placeholder_text="未检测到公网 IPv6")
        self.ipv6_entry.pack(pady=3, padx=20, fill="x")
        self.ipv6_entry.configure(state="readonly")
        self.ipv6_copy = ctk.CTkButton(body, text="复制 IPv6 链接（手机流量可直连）",
                                       command=lambda: self._copy(self.ipv6_entry),
                                       fg_color="gray", state="disabled")
        self.ipv6_copy.pack(pady=2)

        self.mqtt_switch = ctk.CTkSwitch(body, text="MQTT 云同步（网页观看端）", command=self._toggle_mqtt)
        self.mqtt_switch.pack(pady=(10, 4))
        topic_row = ctk.CTkFrame(body, fg_color="transparent")
        topic_row.pack(fill="x", padx=20)
        self.topic_entry = ctk.CTkEntry(topic_row, placeholder_text="MQTT 频道")
        self.topic_entry.insert(0, self.cfg.get("topic", DEFAULT_TOPIC))
        self.topic_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.topic_entry.bind("<Return>", lambda e: self._apply_topic())
        ctk.CTkButton(topic_row, text="应用", width=56, command=self._apply_topic).pack(side="right")
        self.viewer_btn = ctk.CTkButton(body, text="复制网页观看链接", command=self._copy_viewer,
                                        fg_color="gray")
        self.viewer_btn.pack(pady=4)
        ctk.CTkLabel(body, text="提示: 防火墙需放行端口 8088；私有频道更安全",
                     font=("Segoe UI", 11), text_color="gray").pack()

        ctk.CTkFrame(body, height=2, fg_color="#444444").pack(fill="x", padx=20, pady=8)
        ctk.CTkLabel(body, text="HUD 悬浮窗", font=("Segoe UI", 16, "bold")).pack(pady=(4, 4))
        self.hud_var = ctk.BooleanVar(value=bool(self.cfg.get("hud_visible", True)))
        ctk.CTkSwitch(body, text="显示桌面悬浮窗", variable=self.hud_var,
                      command=self._toggle_hud).pack(pady=4)
        ctk.CTkLabel(body, text="拖动移动 · 滚轮缩放 · 右键隐藏",
                     font=("Segoe UI", 11), text_color="gray").pack()
        ctk.CTkLabel(body, text="大小", font=("Segoe UI", 12)).pack(pady=(6, 0))
        self.size_slider = ctk.CTkSlider(body, from_=30, to=150, number_of_steps=120,
                                         command=self._on_size_change)
        self.size_slider.set(int(self.cfg.get("size", 60)))
        self.size_slider.pack(pady=4, padx=20, fill="x")
        self.size_slider.bind("<ButtonRelease-1>", lambda e: self.schedule_save())
        ctk.CTkLabel(body, text="固定颜色（留空 = 按心率区间变色）", font=("Segoe UI", 12)).pack(pady=(6, 2))
        color_row = ctk.CTkFrame(body, fg_color="transparent")
        color_row.pack(fill="x", padx=20)
        self.color_entry = ctk.CTkEntry(color_row, placeholder_text="例如: #00FF00")
        if self.cfg.get("color"):
            self.color_entry.insert(0, self.cfg["color"])
        self.color_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(color_row, text="应用", width=56, command=self._apply_color).pack(side="right")

        ctk.CTkButton(body, text="退出软件", command=self._on_closing,
                      fg_color="#c0392b", hover_color="#922b21").pack(pady=(18, 12), padx=20, fill="x")

    # ---------- 设置持久化 ----------
    def schedule_save(self):
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(600, self._save_now)

    def _save_now(self):
        self._save_job = None
        save_cfg(self.cfg)

    def _save_autoconnect(self):
        self.cfg["autoconnect"] = bool(self.autoconnect_var.get())
        self.schedule_save()

    def set_size(self, size):
        self.cfg["size"] = int(size)
        self.size_slider.set(int(size))
        self.schedule_save()

    def set_hud_visible(self, visible):
        self.cfg["hud_visible"] = bool(visible)
        self.hud_var.set(bool(visible))
        if visible:
            self.hr_widget.deiconify()
        else:
            self.hr_widget.withdraw()
        self.schedule_save()

    def _on_size_change(self, value):
        self.cfg["size"] = int(value)

    def _toggle_hud(self):
        self.set_hud_visible(self.hud_var.get())

    def _apply_color(self):
        val = self.color_entry.get().strip()
        if val and not re.fullmatch(r"#[0-9a-fA-F]{6}", val):
            self.conn_label.configure(text="颜色格式应为 #RRGGBB")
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

    def _set_entry(self, entry, text):
        entry.configure(state="normal")
        entry.delete(0, "end")
        entry.insert(0, text)
        entry.configure(state="readonly")

    def _toggle_web(self):
        if self.web_switch.get():
            if WEB.start():
                self._set_entry(self.ipv4_entry, f"http://{self._get_local_ipv4()}:{WEB_PORT}")
                self.ipv4_copy.configure(state="normal", fg_color="#1f6aa5")
                v6 = self._get_global_ipv6()
                if v6:
                    self._set_entry(self.ipv6_entry, f"http://[{v6}]:{WEB_PORT}")
                    self.ipv6_copy.configure(state="normal", fg_color="#2e8b57")
                else:
                    self._set_entry(self.ipv6_entry, "")
                    self.ipv6_copy.configure(state="disabled", fg_color="gray")
            else:
                self.web_switch.deselect()
                self.conn_label.configure(text=f"Web 启动失败：端口 {WEB_PORT} 被占用")
        else:
            WEB.stop()
            self._set_entry(self.ipv4_entry, "")
            self._set_entry(self.ipv6_entry, "")
            self.ipv4_copy.configure(state="disabled", fg_color="gray")
            self.ipv6_copy.configure(state="disabled", fg_color="gray")
        self.cfg["web"] = bool(self.web_switch.get())
        self.schedule_save()

    def _toggle_mqtt(self):
        if self.mqtt_switch.get():
            MQTT_SYNC.start(self.topic_entry.get().strip() or DEFAULT_TOPIC)
        else:
            MQTT_SYNC.stop()
        self.cfg["mqtt"] = bool(self.mqtt_switch.get())
        self.schedule_save()

    def _apply_topic(self):
        topic = self.topic_entry.get().strip() or DEFAULT_TOPIC
        self.cfg["topic"] = topic
        if MQTT_SYNC.client:
            MQTT_SYNC.stop()
            MQTT_SYNC.start(topic)
        self.schedule_save()

    def _copy(self, entry):
        text = entry.get()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def _copy_viewer(self):
        topic = self.topic_entry.get().strip() or DEFAULT_TOPIC
        from urllib.parse import quote
        self.clipboard_clear()
        self.clipboard_append(f"{PAGES_VIEWER}?topic={quote(topic, safe='')}")

    # ---------- BLE 操作 ----------
    def _start_scan(self):
        self.scan_button.configure(state="disabled", text="扫描中...")
        BLE.send("scan")

    def _on_connect_button(self):
        if self._target_addr:      # 已连接/连接中 -> 断开
            BLE.send("disconnect")
            self._target_addr = None
            self._target_name = None
            self.connect_button.configure(text="连接选中设备", fg_color="#1f6aa5")
            self.device_name_label.configure(text="设备: 无")
        else:
            self._start_connect()

    def _start_connect(self):
        label = self.device_combo.get()
        addr = self.device_list.get(label)
        if not addr:
            return
        self._target_addr = addr
        self._target_name = label.rsplit(" (", 1)[0]
        self.cfg["last_address"] = addr
        self.cfg["last_name"] = self._target_name
        self.schedule_save()
        self.connect_button.configure(text="断开连接", fg_color="#c0392b", state="normal")
        BLE.send("connect", addr, self._target_name)

    # ---------- UI 主循环（事件驱动，仅变化时重绘） ----------
    def _ui_tick(self):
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
                elif kind == "mqtt":
                    self.mqtt_switch.configure(text="MQTT 云同步（已连接）" if ev[1]
                                               else "MQTT 云同步（网页观看端）")
        except queue.Empty:
            pass

        hr = fresh_hr()
        self.hr_widget.refresh(hr, self.cfg.get("color", ""), self.cfg.get("size", 60))
        self.after(150, self._ui_tick)

    def _apply_phase(self, phase, detail):
        key = (phase, detail)
        if key == self._phase_cache:
            return
        self._phase_cache = key
        colors = {"idle": "red", "scanning": "yellow", "connecting": "yellow",
                  "connected": "#00FF00", "reconnecting": "orange"}
        texts = {"idle": "未连接", "scanning": "正在扫描...", "connecting": "连接中...",
                 "connected": "已连接", "reconnecting": f"断线重连（{detail}）"}
        self.status_dot.configure(text_color=colors.get(phase, "red"))
        self.conn_label.configure(text=texts.get(phase, phase))
        if phase == "connected":
            self.device_name_label.configure(text=f"设备: {detail}")
            self.connect_button.configure(text="断开连接", fg_color="#c0392b", state="normal")
            self.scan_button.configure(state="normal", text="扫描设备")
        elif phase == "idle":
            self.device_name_label.configure(text="设备: 无")
            self.connect_button.configure(text="连接选中设备", fg_color="#1f6aa5",
                                          state="normal" if self.device_list else "disabled")
            self.scan_button.configure(state="normal", text="扫描设备")

    def _on_scan_done(self, found):
        self.device_list.update(found)
        names = list(self.device_list.keys())
        if names:
            self.device_combo.configure(values=names, state="normal")
            if not self._target_addr:
                self.device_combo.set(names[0])
                self.connect_button.configure(state="normal")
        else:
            self.device_combo.configure(values=["未找到设备"], state="disabled")
            self.device_combo.set("未找到设备")
        self.scan_button.configure(state="normal", text="扫描设备")
        self._apply_phase("idle" if not self._target_addr else "connecting", "")

    # ---------- 退出 ----------
    def _on_closing(self):
        self.cfg["hud_x"], self.cfg["hud_y"] = self.hr_widget.winfo_x(), self.hr_widget.winfo_y()
        save_cfg(self.cfg)
        BLE.quit()
        MQTT_SYNC.stop()
        WEB.stop()
        try:
            self.hr_widget.destroy()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("blue")
    app = HRControlApp()
    app.mainloop()