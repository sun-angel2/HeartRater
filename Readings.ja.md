# コードガイド — v4.4

[简体中文](Readings.md) · [English](Readings.en.md) · **日本語**

## 1. プロジェクト概要

**プロジェクト名**：HeartRater（ウォッチの心拍数を読み取って共有するツール）

**機能**：スマートウォッチや心拍ベルトの心拍数を Bluetooth で読み取り、Windows のフローティング表示、スマホのウェブページ、配信画面に表示します。Minecraft のスコアボードにも同期できます。

**技術スタック**：

- デスクトップ版：`customtkinter`（UI）、`bleak`（BLE / WinRT）、`flask` + `werkzeug`（ウェブサービス）、`paho-mqtt`（クラウド同期）、`pillow`（フローティング表示の描画とアイコン）。
- ウェブ版：Web Bluetooth API、MQTT over WebSocket、Wake Lock。
- MC ゲートウェイ：`requests`、`paho-mqtt`、`mcrcon`。

## 2. デスクトップ版の本体 `hr.py`

`hr.py` は互いに処理を止めない 4 つの部分で構成され、部分どうしはわずかな共有データだけで情報をやり取りします。

| 部分 | 実行場所 | 役割 |
| :-- | :-- | :-- |
| `HRControlApp` | Tk メインスレッド | UI、ボタン処理、150 ms ごとの表示更新 |
| `BleWorker` | 専用スレッド + 専用 asyncio イベントループ | スキャン、接続、心拍数通知の購読、再接続 |
| `WebManager` / `MqttSync` | それぞれのバックグラウンドスレッド | `/api/hr` の提供、MQTT チャンネルへの心拍数の配信 |
| `HRWidget` | Tk メインスレッド | 透明なフローティング表示 |

### 2.1 共有状態

```python
STATE = {"hr": 0, "ts": 0.0, "connected": False, "name": ""}
LOCK = threading.RLock()
HISTORY = deque(maxlen=60)     # 推移グラフのデータ
EVENT_Q = queue.Queue()         # バックグラウンドスレッド -> UI スレッド
```

- `STATE` の読み取りはすべて `snapshot()` を通します。ロックの内側で辞書全体をコピーして返すため、呼び出し側はロックを保持せず、ロックの入れ子が起きません。
- `live_hr()` はデータが新しいかどうかを判定します。接続中で、最後に心拍数を受け取ってから 6 秒以内のときだけ数値を返し、それ以外は 0 を返します。ウェブ API、UI、MC ゲートウェイがこの規則に依存しているため、オフライン後に古い数値が残り続けることはありません。
- バックグラウンドスレッドは UI を直接操作せず、`EVENT_Q` にイベント（`phase`、`hr`、`scan_done`、`error`）を投入し、UI スレッドが `_ui_tick` で取り出して処理します。

### 2.2 Bluetooth 部分 `BleWorker`

- BLE の処理はすべて専用スレッドのイベントループで動き、コマンドキューから `scan`、`connect`、`disconnect`、`quit` の 4 種類を受け取ります。
- スキャンは `BleakScanner.discover(return_adv=True)` を使い、アドバタイズに含まれる心拍サービス UUID での絞り込みを優先し、iQOO、Watch、Band などのキーワードを含むデバイス名を補助条件にします。
- 接続後は `0x2A37` のキャラクタリスティックを購読します。コールバックは先頭バイトの bit0 を見て、心拍数が uint8 か uint16 かを判定します。
- 切断されると再接続ループに入り、待ち時間は 2、4、8、15 秒と段階的に延び、上限は 15 秒です。ユーザーが明示的に切断した場合やアプリ終了時はループを抜けます。
- Bluetooth の例外は `friendly_error()` で実行可能な文言に変換します（ペアリング、Bluetooth のオフ、ウォッチが心拍サービスを公開していない、など）。

### 2.3 UI `HRControlApp`

- レイアウトは `grid` と `pack` の併用で、ヘッダー、ステータスカード、デバイス欄、3 つのタブ（フローティング表示、リモート共有、このアプリについて）に分かれます。すべてのウィジェットで色を明示し、customtkinter のテーマファイルには依存しません。
- `_ui_tick` は 150 ms ごとに実行され、イベントキューを空にして状態の変化だけを比較します。数値、ステータス文字、フローティング表示の内容はキャッシュされ、内容が変わらなければ再描画しません。
- 接続状態は `idle`、`scanning`、`connecting`、`connected`、`reconnecting` の 5 種類です。`connected` の中でも「データあり」と「心拍数データを待機中」を分けて表示するため、ウォッチが計測していない状態を切断と誤判定しません。
- 接続ボタンは切断も兼ねます。接続中・接続処理中に押すと切断します。
- メインウィンドウは `grid` レイアウトで、伸縮の重みを持つのはステータスカードの行だけです。そのためウィンドウを広げても縮めても、余った高さや足りない高さは折れ線グラフが吸収し、ほかの部分は動きません。
- `_fit_window()` は起動時に 1 回だけ実行します。3 つのタブを順に切り替えて必要な高さを測り、最大値をタブ領域の高さとして採用したうえで、その領域のサイズ伝播を止めます。これによりタブを切り替えてもウィンドウの大きさは変わりません。あわせて最小サイズを設定し、前回の大きさと位置を復元します。

### 2.4 フローティング表示 `HRWidget`

- `overrideredirect` と `-transparentcolor` で背景を透明にし、カラーキーは `#000001` です。
- 数字は Pillow でグレースケールのアンチエイリアス画像として描き、カラーキーの背景に合成します。透明なカラーキー上でシステムフォントが起こす色のにじみを避けられます。
- 文字サイズは `tk scaling` でピクセルに換算するため、Windows の表示スケールが違っても見た目の大きさが揃います。
- マウス透過は、ウィンドウに `WS_EX_TRANSPARENT` 拡張スタイルを付けて実現します。
- ドラッグ終了後に座標を設定ファイルへ書き込みます。ホイールでの文字サイズは 30〜150 の範囲です。

### 2.5 ウェブサービスと MQTT

- `WebManager` は `::` と `0.0.0.0` でそれぞれ `werkzeug` のサーバーを起動し、終了時は個別に `shutdown` するためポートはすぐ解放されます。
- `/api/hr` は `{hr, connected, ts, device}` を返します。ルートパスは心拍アニメーション付きの視聴ページを返します。
- `MqttSync` は paho 2.x の `connect_async` を使い、再接続はライブラリに任せます。接続の確認が取れてから配信し、切断時は `hr=0` を 1 回だけ配信します。

### 2.6 安定性のための仕組み

- **クラッシュログ**：`sys.excepthook`、`threading.excepthook`、`Tk.report_callback_exception` を引き継ぎ、例外を exe と同じフォルダの `hr_error.log` に書き出します。
- **単一インスタンス**：起動時に名前付きミューテックス `HeartRater.Desktop.SingleInstance` を作成し、すでに存在する場合は通知して終了します。
- **終了処理**：設定を保存し、BLE、MQTT、ウェブサービスを止めてから `os._exit(0)` を呼び、インタプリタ終了時の WinRT バックグラウンドスレッドの後始末を飛ばします。
- **タスクバーのアイコン**：`SetCurrentProcessExplicitAppUserModelID` により、タスクバーが exe に埋め込まれたアイコンを使うようにします。

## 3. その他のファイル

### 3.1 `HR-Sync-2-mc.py`（MC 同期ゲートウェイ）

- 設定は `mc_sync_config.json` に保存され、初回実行時に自動生成されます。
- `RconLink` は RCON の常時接続を維持し、切断されると自動で再接続します。心拍数が変わらないときはコマンドを送らず、60 秒ごとに 1 回だけ再送します。
- データソースは HTTP ポーリングと MQTT 購読に対応し、起動時に `heart_rate` のスコア項目を自動作成します。

### 3.2 ウェブページ

- `sender.html`：Web Bluetooth でウォッチに接続し、自動再接続、画面の常時点灯、プライベートチャンネル、`?topic=` パラメータに対応します。
- `index.html`：MQTT チャンネルを購読する視聴ページで、実際の心拍数で心拍アニメーションを動かし、6 秒データがなければ自動でオフライン表示にします。背景は真っ黒で、OBS のカラーキーで抜きやすい作りです。
- `pulsoid.html`：Pulsoid Widget を埋め込むページで、`?id=` と `?url=` で上書きできます。

### 3.3 アセットとパッケージング

- `assets/app.ico`：16〜256 ピクセルのマルチサイズアイコンで、exe のファイルアイコンとウィンドウアイコンに使います。
- `assets/icon.png`：512 ピクセルの透過アイコンで、UI 内の表示と README に使います。
- `HeartRateMonitor_v4.4.spec`：PyInstaller の設定で、customtkinter と bleak のリソースをすべて収集し、`assets/` フォルダも同梱します。
- `v4.4编译.bat`：1 行のコマンドでビルドを完了します。

## 4. 構成図

```mermaid
graph TD
    Watch[ウォッチ / 心拍ベルト] -->|BLE| PC[hr.py デスクトップ版]
    Watch -->|Web Bluetooth| Sender[sender.html Android スマホ]

    PC --> HUD[デスクトップのフローティング表示]
    PC -->|HTTP :8088 デュアルスタック| LAN[LAN / IPv6 ウェブ視聴]
    PC -->|MQTT 配信| Broker[broker.emqx.io]
    Sender -->|MQTT 配信| Broker

    Broker -->|MQTT 購読| Viewer[index.html 視聴ページ]
    Broker -->|MQTT 購読| MC[HR-Sync-2-mc.py ゲートウェイ]
    LAN -->|HTTP ポーリング| MC
    MC -->|RCON 常時接続| Server[Minecraft スコアボード]
```

## 5. BLE プロトコル

標準の心拍サービスは `0x180D`、心拍数のキャラクタリスティックは `0x2A37` です。値の先頭バイトはフラグで、bit0 が 1 のとき心拍数は 2 バイト（リトルエンディアンの uint16）、そうでなければ 1 バイト（uint8）です。