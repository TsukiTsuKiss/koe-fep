# koe-fep

ハンズフリーの音声 FEP（フロントエンドプロセッサ）。
マイクに向かって話すだけで、フォーカス中のアプリにテキストを流し込む。

- **ハンズフリー**: push-to-talk 不要。発話区間の検出は認識エンジンに任せる
- **疎結合**: アプリ側の改修なし。キー注入 / 標準出力などのアダプタで出力する
- **汎用設計・AmiVoice 実装**: エンジンは差し替え可能な抽象 1 枚。最初のエンジンは
  [AmiVoice API](https://acp.amivoice.com/amivoice_api/)（日本語特化・単語登録が核）

構想の詳細は [docs/concept.md](./docs/concept.md) を参照。

> **状態: 動作確認済み（開発中）**。実 API キーでの疎通・マイク入力・VAD・
> キー注入（wtype）・音声コマンド（そうしん → Enter）まで実機で動作確認済み。
> ブラウザのチャット入力へのハンズフリー音声入力が実際に使える。

## 予定している使い方

```bash
export AMIVOICE_API_KEY=...

# フォーカス中のアプリへキー注入（MultiRoleStudioWeb / CLI のチャット入力に）
koe-fep --output type

# 単語登録つき（固有名詞の誤認識対策。AmiVoice の見せ場）
koe-fep --output type --words "こえFEP こええふいーぴー|MyPedia まいぺでぃあ"

# 確定テキストを標準出力へ（シェルパイプ）
koe-fep --output stdout

# 確定方式: 発話を溜めて「そうしん」で1行にまとめて出力、「もとい」で破棄
koe-fep --output stdout --confirm
```

- 「そうしん」「送信」「どうぞ」と話すと Enter を送る（音声コマンド。単独発話のみ有効。
  誤認識は AmiVoice の単語登録で抑える）
- 「もとい」または「キャンセル」と話すと未送信の入力を全消去する（言い直し用。
  「もとい」は自動で単語登録されるが認識が揺れることがあり、「キャンセル」が確実）
- コマンド語は差し替え可能（例: `--cmd-enter "エンター"`。実測で「エンター」は安定認識）。
  「改行」のように同音異義語に負ける語（実測では「開業」になる）は単語登録と併用する:
  `--cmd-enter "改行" --words "改行 かいぎょう"`。
  単独の発話だけがコマンドになり、文中の同じ語は本文として入力される

## セットアップ

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

- キー注入（`--output type`）には [ydotool](https://github.com/ReimuNotMoe/ydotool)（Wayland / X11 両対応、要デーモン）
  または [wtype](https://github.com/atx/wtype)（wlroots 系 Wayland 用、デーモン不要）が必要。両方あれば ydotool を優先
- キー注入先では **IME を直接入力モード（日本語変換オフ）にする**。koe-fep は変換済みの
  テキストを送るため、IME を経由すると変換中状態になってしまう（koe-fep が IME の代わり）
- マイク取り込みには PortAudio と、PipeWire 環境では ALSA プラグインが必要
  （`sudo apt install libportaudio2 pipewire-alsa`。後者が無いと ALSA の既定デバイスに
  入力が現れず、マイクを掴めないことがある）

## 構成

```
マイク → VAD ゲート → 認識エンジン（AmiVoice） → 確定テキスト → 出力アダプタ（type / stdout）
```

| パス | 役割 |
|---|---|
| `koe_fep/engine.py` | エンジン抽象（音声チャンク → 確定テキストの列） |
| `koe_fep/engines/amivoice.py` | AmiVoice WebSocket ストリーミング |
| `koe_fep/vad.py` | 無音区間をローカルで切り、API 送信時間（課金対象）を節約 |
| `koe_fep/audio.py` | マイク取り込み（16kHz / 16bit / mono） |
| `koe_fep/outputs/` | 出力アダプタ（ydotool キー注入、標準出力） |
| `koe_fep/cli.py` | CLI エントリポイント |

## テスト

```bash
.venv/bin/python -m pytest
```
