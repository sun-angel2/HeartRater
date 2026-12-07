# -*- coding: utf-8 -*-
"""
HeartRater -> Minecraft 计分板同步网关 v2
- 配置外置：mc_sync_config.json（首次运行自动生成，改完重跑即可）
- RCON 长连接：不再每条指令新建连接，断线自动重连
- 数值去重：心率没变不发指令，降低服务器负担
- HTTP 轮询（桌面版 /api/hr）+ MQTT 订阅（网页版 / 桌面云同步）双数据源
"""
import json
import os
import sys
import time

import requests
import paho.mqtt.client as mqtt
from mcrcon import MCRcon

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "mc_sync_config.json")
EXAMPLE_PATH = os.path.join(BASE_DIR, "mc_sync_config.example.json")

DEFAULT_CONFIG = {
    "rcon": {"host": "127.0.0.1", "port": 25575, "password": "123456"},
    "mqtt": {"broker": "broker.emqx.io", "port": 1883},
    "poll_interval": 1,
    "auto_setup_objective": True,
    "players": {
        "玩家ID示例": {"type": "http", "source": "http://[你的IPv6地址]:8088/api/hr"},
        "网页版玩家示例": {"type": "mqtt", "topic": "iqoo_watch_share/hr_data"}
    }
}


def load_config():
    if not os.path.exists(CONFIG_PATH):
        src = EXAMPLE_PATH if os.path.exists(EXAMPLE_PATH) else None
        if src:
            with open(src, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        else:
            cfg = DEFAULT_CONFIG
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print(f"已生成配置文件 {CONFIG_PATH}\n请修改 RCON 密码与玩家列表后重新运行。")
        sys.exit(0)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


class RconLink:
    """持久 RCON 连接，失败自动重连；心率变化才发指令。"""

    def __init__(self, cfg):
        self.host = cfg["host"]
        self.port = int(cfg["port"])
        self.password = cfg["password"]
        self.conn = None
        self.last_sent = {}     # player -> (hr, ts)

    def _ensure(self):
        if self.conn is None:
            self.conn = MCRcon(self.host, self.password, port=self.port)
            self.conn.connect()
            print(f"RCON 已连接 {self.host}:{self.port}")

    def command(self, cmd):
        self._ensure()
        return self.conn.command(cmd)

    def setup(self):
        try:
            self.command('scoreboard objectives add heart_rate dummy "心率"')
        except Exception as e:
            print(f"RCON 连接失败: {e}")
            self._drop()

    def update(self, player, hr):
        if not hr or hr <= 0:
            return
        prev = self.last_sent.get(player)
        now = time.time()
        # 数值未变且 60 秒内发过 -> 跳过（60 秒重发一次防服务器重启丢分）
        if prev and prev[0] == hr and now - prev[1] < 60:
            return
        try:
            self.command(f"scoreboard players set {player} heart_rate {hr}")
            self.last_sent[player] = (hr, now)
        except Exception as e:
            print(f"RCON 错误({player}): {e}")
            self._drop()

    def _drop(self):
        if self.conn:
            try:
                self.conn.disconnect()
            except Exception:
                pass
            self.conn = None

    def close(self):
        self._drop()


def main():
    cfg = load_config()
    players = cfg.get("players", {})
    interval = max(0.5, float(cfg.get("poll_interval", 1)))
    rcon = RconLink(cfg["rcon"])
    if cfg.get("auto_setup_objective", True):
        rcon.setup()

    session = requests.Session()
    http_players = {p: c for p, c in players.items() if c.get("type") == "http"}
    mqtt_players = {c["topic"]: p for p, c in players.items()
                    if c.get("type") == "mqtt" and c.get("topic")}

    mqtt_client = None
    if mqtt_players:
        def on_connect(client, userdata, flags, reason_code, properties=None):
            for t in mqtt_players:
                client.subscribe(t)
                print(f"已订阅 MQTT 频道: {t}")

        def on_message(client, userdata, msg):
            try:
                hr = json.loads(msg.payload.decode()).get("hr")
                player = mqtt_players.get(msg.topic)
                if player:
                    rcon.update(player, hr)
            except Exception:
                pass

        mqtt_client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                                  client_id="heartrater-mc-gateway")
        mqtt_client.reconnect_delay_set(1, 15)
        mqtt_client.on_connect = on_connect
        mqtt_client.on_message = on_message
        try:
            mqtt_client.connect_async(cfg["mqtt"]["broker"], int(cfg["mqtt"]["port"]), 60)
            mqtt_client.loop_start()
        except Exception as e:
            print(f"MQTT 启动失败: {e}")
    else:
        print("当前配置无 MQTT 玩家，跳过 MQTT")

    print("服务器心率同步网关已启动 (Ctrl+C 退出)")
    try:
        while True:
            for player, c in http_players.items():
                try:
                    resp = session.get(c["source"], timeout=2)
                    if resp.status_code == 200:
                        rcon.update(player, resp.json().get("hr"))
                except requests.RequestException:
                    pass    # 网络波动正常，不刷屏
            time.sleep(interval)
    except KeyboardInterrupt:
        print("停止运行")
    finally:
        if mqtt_client:
            mqtt_client.loop_stop()
            mqtt_client.disconnect()
        rcon.close()


if __name__ == "__main__":
    main()