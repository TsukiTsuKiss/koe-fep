# koe-fep

ハンズフリーの音声 FEP（フロントエンドプロセッサ）。
マイクに向かって話すだけで、フォーカス中のアプリにテキストを流し込む。

- **ハンズフリー**: push-to-talk 不要。発話区間の検出は認識エンジンに任せる
- **疎結合**: アプリ側の改修なし。キー注入 / 標準出力などのアダプタで出力する
- **汎用設計・AmiVoice 実装**: エンジンは差し替え可能な抽象 1 枚。最初のエンジンは
  [AmiVoice API](https://acp.amivoice.com/amivoice_api/)（日本語特化・単語登録が核）

構想の詳細は [docs/concept.md](./docs/concept.md) を参照。
別試作の[感情コンバーター](./emotion_converter/README.md)では、手動で選んだ
表現モードを VOICEVOX の話し方に反映できます。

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

# 感情分析対応の非同期 HTTP v2（発話ごとに認識。VAD による区切りが必要）
koe-fep --engine amivoice-async --output type

# 声の傾向に応じて試験的に ✨ を付ける（既定では無効）
koe-fep --engine amivoice-async --output stdout --lively-emoji

# 絵文字なし / 従来の1個 / 複数の絵文字（おじさん構文風）を選択
koe-fep --engine amivoice-async --output stdout --emoji-mode none
koe-fep --engine amivoice-async --output stdout --emoji-mode single
koe-fep --engine amivoice-async --output stdout --emoji-mode ojisan --sentiment-config sentiment.example.json

# 語尾を追加せず、絵文字だけ付ける
koe-fep --engine amivoice-async --output stdout --emoji-mode ojisan --no-ojisan-suffix

# 語尾とビックリマークを感情強度に応じて強める
koe-fep --engine amivoice-async --output stdout --emoji-mode ojisan --sentiment-config sentiment.example.json --emotion-amplify

# 語尾と絵文字を付けず、本文だけ返すポーカーフェースモード
koe-fep --engine amivoice-async --output stdout --emoji-mode ojisan --emotion-suppress

# ジョブ登録と完了待ちの所要時間も表示
koe-fep --engine amivoice-async --output stdout --emoji-mode ojisan --sentiment-config sentiment.example.json --timing
```

`amivoice-async` は各発話を WAV として AmiVoice 非同期 HTTP v2 に送り、
認識テキストを出力します。感情分析の数値はセグメントごとに時間範囲と全項目を
stderr に表示します。`--lively-emoji` を指定すると、2セグメント以上の時間加重平均が
`energy >= 25`、`excitement >= 18`、`emo_cog >= 140` をすべて満たす本文に ✨ を添えます。
音声コマンドには付けません。閾値は少数の実験に基づく仮値で、個人の普段の声との
比較や喜怒哀楽の判定ではなく、誤判定の可能性があります。音声は `loggingOptOut=True`
を指定して送信します。このエンジンでは発話区切りのため VAD が必須で、
`--no-vad` は併用できません。ジョブ完了を待つため、既定の WebSocket モードより
認識結果の出力が遅れます。認識信頼度不足などで発話が拒否された場合（コード `o`）は、
ジョブ登録時・処理中のどちらでも stderr に通知してその発話をスキップし、聞き取りを続けます。
認証・通信などのエラーは終了します。
`--timing` は認識成功時、ジョブ登録の通信時間、完了待ちの合計時間とそのうちの
状態確認の通信時間・待機時間を stderr に表示します。完了待ちにはサーバ処理や通信が
含まれますが、それらを個別に測るものではありません。VAD による発話終了待ちや
マイク入力の滞留、出力処理の時間は含みません。

`--emoji-mode` は `none`（既定）、`single`、`ojisan` から選びます。`single` は
従来の `--lively-emoji` と同じです。`ojisan` は本文の認識語を変えず、
声の傾向に応じた短い語尾を本文末尾に加えます。さらに主要指標の時間加重平均を
それぞれ閾値と比較し、該当する絵文字を文末に順番に付けます。
該当なしなら語尾・絵文字を付けません。`single` は2セグメント以上、`ojisan` は1セグメント以上で
判定します。必要な値や時間範囲の欠落・不正時、音声コマンドには付けません。
`single` / `ojisan` は `amivoice-async` が必要です。
`--no-ojisan-suffix` は `ojisan` 専用で、追加の語尾を省き、絵文字だけを付けます。
`--emotion-amplify` と併用すると絵文字・記号の増幅は有効のままです。
`--emotion-amplify` は `ojisan` 専用で、強い感情の傾向では語尾を強め、
ビックリマークを追加します。既定では無効で、感情や人柄を断定せず試験的な表現です。
`--emotion-suppress` は `ojisan` 専用のポーカーフェースモードで、語尾・絵文字を一切付けず、
認識本文だけを出力します。感情解析自体は行われますが、出力表現には反映しません。

| 指標 | 既定の仮閾値 | 絵文字 |
|---|---:|---|
| energy | 25 | 💪 |
| excitement | 18 | ✨ |
| anticipation | 30 | 🎶 |
| hesitation | 20 | 😅 |
| uncertainty | 15 | 🤔 |
| stress | 30 | 💦 |
| aggression | 30 | 😤 |
| atmosphere | 3 | 🌤 |
| extreme_emotion | 15 | ❗ |
| passionate | 20 | 🔥 |
| confidence | 20 | 👍 |

この対応と閾値は表現を試すための仮設定であり、実際の感情を示すものではありません。
特に1セグメントでは揺らぎの影響を受けやすく、発話の口調と一致するか、
誤解を生まないか、独立した検証はできていません。

[試験用の設定例](./sentiment.example.json)は、energy を14、
excitement を17、emo_cog を100、anticipation を5、hesitation を18、
uncertainty を16、stress を50に加え、aggression は30、atmosphere は3、
extreme_emotion は15、passionate は15、confidence は20に設定しています。
起動時に指定して試せます。
少数の録音と発話に基づく仮値で、平静な読みでも絵文字が付いたり、
逆に声の傾向に合う絵文字が付かなかったりする可能性があります。

```bash
koe-fep --engine amivoice-async --output stdout --lively-emoji --sentiment-config sentiment.example.json

# 自分で調整する場合は設定例をコピーして編集
cp sentiment.example.json sentiment.json
# sentiment.json の調整したい閾値を編集する
koe-fep --engine amivoice-async --output stdout --lively-emoji --sentiment-config sentiment.json
```

設定例は少数の録音で試した仮値で、誤解を生む絵文字が増える可能性があります。
JSON は上記11指標と、`single` 用の `emo_cog` の閾値を指定できます。省略した項目は既定値
（`emo_cog` は140）を使い、0以上の有限な数値のみ受け付けます。設定ファイルを指定しない場合も
既定値を使います。ファイルは起動時に読み込み、存在しないファイルや不正な設定はエラーで終了します。
設定は `--lively-emoji` または `--emoji-mode single` / `ojisan` と併用する必要があり、
ファイルだけでは絵文字は有効になりません。
設定変更後は再起動してください。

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
| `koe_fep/engines/amivoice_async.py` | AmiVoice 非同期 HTTP v2（発話単位・感情分析） |
| `koe_fep/vad.py` | 無音区間をローカルで切り、API 送信時間（課金対象）を節約 |
| `koe_fep/audio.py` | マイク取り込み（16kHz / 16bit / mono） |
| `koe_fep/outputs/` | 出力アダプタ（ydotool キー注入、標準出力） |
| `koe_fep/cli.py` | CLI エントリポイント |

## テスト

```bash
.venv/bin/python -m pytest
```
