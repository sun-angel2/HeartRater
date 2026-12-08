# 上級ガイド

[简体中文](advanced.md) · [English](advanced.en.md) · **日本語**

設定を書き換えたい、自分でビルドしたい、サーバーと連携したいという方向けのドキュメントです。基本的な使い方は [README](../README.ja.md) を参照してください。

## 構成

```mermaid
graph TD
    Watch[ウォッチ / 心拍ベルト] -->|BLE| PC[hr.py デスクトップ版]
    Watch -->|Web Bluetooth| Sender[sender.html Android スマホ]

    PC --> HUD[デスクトップのフローティング表示]
    PC -->|HTTP :8088 IPv4+IPv6| LAN[LAN / IPv6 ウェブ視聴]
    PC -->|MQTT 配信| Broker[broker.emqx.io]
    Sender -->|MQTT 配信| Broker

    Broker -->|MQTT 購読| Viewer[index.html 視聴ページ]
    Broker -->|MQTT 購読| MC[HR-Sync-2-mc.py ゲートウェイ]
    LAN -->|HTTP ポーリング| MC
    MC -->|RCON 常時接続| Server[Minecraft サーバーのスコアボード]
```

- デスクトップ版とウェブ送信側は同じ MQTT の経路を使うため、視聴側はデータの出どころを意識する必要がありません。
- どの経路も切断されれば自動で再接続し、6 秒以上データがなければオフラインとして扱います。

## デスクトップ版の設定 `hr_config.json`

exe と同じフォルダに自動生成されます。編集する前にアプリを終了してください。

| キー | 既定値 | 説明 |
| :-- | :-- | :-- |
| `size` | 60 | フローティング表示の文字サイズ（30〜150、ホイールで調整可） |
| `color` | `""` | 固定色 `#RRGGBB`。空なら心拍数の範囲に応じて色が変わります |
| `hud_visible` / `hud_x` / `hud_y` | true / 自動 | 表示の有無と位置の記憶 |
| `click_through` | false | マウス透過（オンにするとマウス操作を一切受け付けません） |
| `win_w` / `win_h` / `win_x` / `win_y` | 自動 | ウィンドウの大きさと位置。終了時に保存 |
| `win_max` | false | 前回終了時にウィンドウが最大化されていたか |
| `web` | false | 起動時にウェブサービス（ポート 8088）を自動で開始 |
| `mqtt` | false | 起動時に MQTT 同期を自動で開始 |
| `topic` | `iqoo_watch_share/hr_data` | MQTT チャンネル。プライベートな名前に変更を推奨 |
| `last_address` / `last_name` / `autoconnect` | — / — / true | 起動時に前回のデバイスへ自動接続 |

## HTTP API

`GET /api/hr` → `{"hr": 78, "connected": true, "ts": 1765000000.0, "device": "iQOO Watch GT"}`

- `hr` が 0 の場合はオフライン、または 6 秒以上データが届いていない状態です（古い値が残り続けることはありません）。
- ウェブサービスは IPv4 の `0.0.0.0` と IPv6 の `::` の両方で待ち受け、スイッチを切ると実際に待ち受けを停止します。

## クラッシュログ `hr_error.log`

exe と同じフォルダに置かれ、エラーが起きたときだけ書き込まれます。内容は時刻、発生箇所（メインスレッド / バックグラウンドスレッド / UI コールバック）、完全なスタックトレースです。正常時は作成されません。不具合を報告するときは Issue に添付してください。

終了後に `hr_error.log` に内容が残っていれば、画面上に表示されなかったとしても、実行中にエラーが起きたということです。

## MQTT のプライベートチャンネル

既定のチャンネル `iqoo_watch_share/hr_data` は公開されており、誰でも購読できます。次のようにしてください。

1. デスクトップ版は「MQTT 同期」の下でチャンネル名を変更し（例：`heartrater/ランダムな文字列`）適用します。ウェブ送信側は「プライベートチャンネルを生成」を押します。
2. 「視聴リンクをコピー」で共有します。リンクには `?topic=` が含まれるため、相手は開くだけで視聴できます。
3. 視聴側・送信側とも `?topic=xxx` の URL パラメータに対応し、送信側は前回のチャンネルを記憶します。

ブローカーは公開の `broker.emqx.io:1883`（ウェブは WSS 8084）です。自前で用意する場合は `hr.py` 冒頭の定数を変更してください。

## MC ゲートウェイの設定 `mc_sync_config.json`

`HR-Sync-2-mc.py` の初回実行時に自動生成されます（`mc_sync_config.example.json` を参照）。gitignore の対象です。

```json
{
  "rcon": { "host": "127.0.0.1", "port": 25575, "password": "RCON のパスワード" },
  "mqtt": { "broker": "broker.emqx.io", "port": 1883 },
  "poll_interval": 1,
  "auto_setup_objective": true,
  "players": {
    "自分のゲーム ID": { "type": "http", "source": "http://[IPv6 アドレス]:8088/api/hr" },
    "友人のゲーム ID": { "type": "mqtt", "topic": "heartrater/自分のプライベートチャンネル" }
  }
}
```

- RCON は常時接続で、切断されれば自動で再接続します。心拍数が変わらないときはコマンドを送らず、60 秒ごとに 1 回だけ再送します（サーバー再起動でスコアが消えるのを防ぐため）。
- `auto_setup_objective` は `heart_rate` のスコア項目を自動作成します。サイドバーに表示するには
  `scoreboard objectives setdisplay sidebar heart_rate` を自分で実行してください。
- IPv6 アドレスは変わるため、長く使うならパソコンに DDNS ドメインを割り当てるか、MQTT のデータソースを使ってください。

## ビルド（Windows）

```bash
pip install -r requirements.txt pyinstaller
pyinstaller HeartRateMonitor_v4.3.spec
# 生成物: dist/HeartRateMonitor_v4.3.exe
```

`v4.3编译.bat` をダブルクリックしても同じです。BLE は bleak の WinRT バックエンドに依存し、ビルドフックが自動で収集します。アイコンは `assets/app.ico` を使い、exe のファイルアイコンとウィンドウアイコンの両方に適用されます。`assets/` フォルダも exe に同梱されます。

## ディレクトリ構成

```
hr.py                     デスクトップ版の本体（GUI + BLE + Web + MQTT）
HR-Sync-2-mc.py           MC スコアボード同期ゲートウェイ
index.html                ウェブ視聴ページ（MQTT 購読）
sender.html               ウェブ送信ページ（Web Bluetooth + MQTT 配信）
pulsoid.html              Pulsoid Widget 埋め込みページ（?id= / ?url= で上書き）
assets/                   アイコン（app.ico マルチサイズ、icon.png 512 px）
docs/                     上級ガイド、画面キャプチャ、デモ GIF
HeartRateMonitor_v4.3.spec / v4.3编译.bat   ビルド設定
mc_sync_config.example.json  MC ゲートウェイの設定テンプレート
requirements.txt          Python の依存関係
Readings.md               コードガイド
```

## BLE プロトコル

標準の心拍サービス `0x180D` / キャラクタリスティック `0x2A37`：先頭バイトの bit0 が、心拍数が uint8 か uint16（リトルエンディアン）かを決めます。
スキャンはアドバタイズに含まれる心拍サービス UUID で絞り込み、デバイス名のキーワード（iQOO/Watch/Band など）を補助条件にします。