# koe-fep 構想

作成: 2026-12-02（MultiRoleStudio 開発中の対話から）

## 一言でいうと

**ハンズフリーの音声 FEP（フロントエンドプロセッサ）**。
マイクに向かって話すだけで、フォーカス中のアプリ（どんなアプリでも）にテキストが流し込まれる。
DOS 時代の FEP（アプリの手前に挟まる日本語入力）の音声版。

## 動機

- MultiRoleStudio / MultiRoleStudioWeb のチャット入力を、キーボードから**手を離したまま**行いたい。
- アプリとは**疎結合**のテキスト入力ツールにする。MultiRoleStudio 専用にせず、シェルの入力にも、任意のアプリにも使えるようにする。
- きっかけ: Zenn × AmiVoice コンテスト（下記）。

## 差別化（先行事例との違い）

類似ツールに [t-sumita/voice-fep](https://github.com/t-sumita/voice-fep) がある。
公開 README で確認できる範囲では、Ctrl+Space の長押しで録音し、Gemini またはローカル Whisper で文字起こしして、
アクティブな画面へ入力する Windows 向けツール。Gemini モードではフィラー除去や句読点補正を行い、
ローカル Whisper モードも選べる。モードごとの処理場所を混同せず、Gemini モードまでローカル処理とは説明しない。

| 比較軸 | voice-fep | koe-fep |
|---|---|---|
| 録音操作 | ホットキー長押し（Push-to-Talk） | ハンズフリーを目指す |
| 認識・整形 | Gemini またはローカル Whisper。Gemini ではフィラー除去なども行う | AmiVoice を最初の認識エンジンとし、単語登録を活用する |
| 主な出力先 | アクティブな画面へのテキスト入力 | キー注入に加え、stdout などの出力アダプタを提供する |
| 主な対象 | Windows の汎用音声入力 | Linux / シェルを含む疎結合な音声 FEP |

koe-fep 単体の差別化は、ハンズフリー、AmiVoice と単語登録、Linux / シェル向けの出力アダプタに置く。
感情絵文字と MultiRoleStudio の複数 AI・VOICEVOX を組み合わせた体験は、FEP 単体の機能ではなく、
MultiRoleStudio と連携した場合の拡張価値として説明する。

その組み合わせでは、音声から推定したパラ言語の傾向を絵文字で添え、MultiRoleStudio が応答を生成し、
VOICEVOX で返す双方向の体験を目指す。絵文字は「本音の抽出」ではなく、対話を補助する不確かな手がかりとして扱う。

## 設計方針

**設計は汎用、実装は専用**（締切と拡張性の両取り）。

- 音声認識エンジンの抽象は薄く1枚だけ:「音声チャンクを受け取り、確定テキストを順に返す」。
- 実装するエンジンは当面 **AmiVoice のみ**。ローカル Whisper 等は将来構想（無償枠の制約があるため、常用にはいずれ必要になる見込み）。
- エンジンを差し替えられる構造は、MultiRoleStudio / MyPedia のプロバイダー抽象と同じ流儀。

### 構成

```
マイク → VAD ゲート → 認識エンジン（AmiVoice） → 確定テキスト
                                                 ├─ type（キー注入。MultiRoleStudio Web / CLI 共通）← 最初の目標
                                                 ├─ stdout（シェルへパイプ）← 第2弾
                                                 └─ clipboard / WebSocket 配信 ← 将来
```

- **VAD ゲート**: 無償枠（通常月60分、コンテスト中はクーポンで月10時間）を守るため、
  「声がある区間だけ API へ送る」ローカルゲートを挟む。課金対象は送った音声時間。
  流しっぱなし（1日20分で10時間/月が尽きる）を防ぐ要。
- **キー注入アダプタ**: チャット中はフォーカスが入力欄にあるため、
  Web（ブラウザの Gradio テキストボックス）も CLI（ターミナル）も**同じアダプタ1つ**で流し込める。
  MultiRoleStudio 本体の改修はゼロ。
- **FEP らしい「確定」**: テキストは入力欄に溜まり、音声コマンド（例:「そうしん」→ Enter）で送信。
  誤認識をユーザーが目で確認してから送る IME 的な安全弁。
  コマンド語の誤認識は AmiVoice の**単語登録**で潰す（ここが見せ場）。

### 声の雰囲気を絵文字で添える（構想）

AmiVoice の感情分析結果を各アプリ固有のデータ形式に変換するのではなく、
認識テキストに絵文字を添えたプレーンテキストとして出力する。
これにより、MultiRoleStudio 専用の連携を作らず、既存のキー注入や stdout の出力先で利用できる。

- 感情分析には AmiVoice Cloud Platform の**非同期 HTTP v2**を使う。感情分析は WebSocket に対応していないため、
  ストリーミング認識とは別の経路として、発話単位の音声をバッファして送信する。
  `d` パラメータには `sentimentAnalysis=True` を指定する。
- 認識テキストと ESAS の数値をそのまま出力せず、カスタマイズ可能なルール辞書で絵文字に変換する。
  異なるパラメータの生値を直接比較せず、各パラメータの範囲に応じた閾値を使う。
- 20 項目すべての組み合わせは作らず、関係のある少数の指標をグループ化したルールから始める。
  例: Joy と Excitement が高い場合は 😄、Stress と Agitation が高い場合は 😓、
  Hesitation と Uncertainty が高い場合は 🤔。Energy 単独から悲しみなどを推定しない。
- 一致するルールがなければ、既定では絵文字を付けない。設定で「推測して付ける」動作も選べるが、
  推測は既知の指標グループに限定し、候補が曖昧なら付けない。
- 付与は基本 1 個までとし、2 個の組み合わせは意味を定義したルールに限る（例: 😅💦）。
  上位スコアを機械的に並べたり、矛盾する絵文字を重ねたりしない。
- 感情分析は声からの不確かな手がかりとして扱い、発話者の本音や隠れた感情を断定しない。
  感情メタデータを読み上げる音声合成へ渡す場合は、合成直前に絵文字部分を除去する。

```text
マイク → 発話単位の音声バッファ → AmiVoice 非同期 HTTP v2（認識＋ESAS）
                                      → ルール辞書で絵文字付与
                                      → type / stdout（プレーンテキスト）
```

この経路は既存の WebSocket ストリーミング認識とは別機能として実装する。

#### 疎通確認の記録（2026-12-07）

公式の[サンプル音声 test.wav](https://docs.amivoice.com/amivoice-api/manual/getting-started/)
（16kHz / 16bit / mono、約9.6秒。レスポンスの`audio_md5`が公式ドキュメント記載の
`40f59fe5fc7745c33b33af44be43f6ad`と一致）を使い、以下を確認した。

- 同期 HTTP `/v1/recognize`（`-a-general`）: 認識成功。confidence 0.995。
- 非同期 HTTP v2 `/v2/recognitions`（`grammarFileNames=-a-general sentimentAnalysis=True`）:
  ジョブは queued → started → completed と遷移し、約40秒で完了。
  認識テキストは同期 HTTP と同一で、感情分析は約2秒ごとの6セグメントが返った。

レスポンス全文（アカウント識別子は伏せ字）は
[docs/samples/sentiment-analysis-official-sample.json](./samples/sentiment-analysis-official-sample.json) に保存。

実装に効く観察:

- レスポンスの JSON キーはドキュメントの英語名ではなく短い別名。
  例: Joy→`content`、Agitation→`upset`、Emotional Balanced Logical→`emo_cog`、
  Brain Activity→`brain_power`、Aggression Anger→`aggression`。
  ルール辞書はこの実キー名で書く。正式な対応表は
  `https://acp-dsrpp.amivoice.com/v2/sentiment-analysis/ja/result-parameters.json` で取得できる。
- 落ち着いたナレーション音声でも `stress` はセグメント間で12〜55と大きく変動し、
  `hesitation`（10〜21）や `uncertainty`（12〜17）も常に少し出る。
  単一セグメント・単一パラメータの閾値判定はノイズに弱く、
  複数セグメントの傾向と複数指標の組み合わせで判定する方針が妥当と裏付けられた。
- `content` / `excitement` / `passionate`（Joy 系）はこの音声ではほぼゼロ〜低く、
  `emo_cog` は66〜95と高い（論理寄りの読み上げらしい傾向）。

## 最初の目標

1. MultiRoleStudioWeb / MultiRoleStudio（CLI）のチャット入力をハンズフリーで行えること。
2. その次にシェル入力（stdout アダプタ、またはターミナルへのキー注入）。

## 制作過程を追えるコミット方針

- ひとつの目的にまとまる変更ごとにコミットし、機能・修正・ドキュメントなど無関係な変更をまとめない。
- コミットメッセージは既存の形式に合わせて `feat:`、`fix:`、`docs:`、`test:` などの種別を付け、変更の目的が分かる短い件名にする。
- 実装だけでは理由が伝わらない設計判断や方針転換は、コミット本文またはこの構想メモに背景を残す。会話の全記録ではなく、判断と理由を要約する。
- 可能な範囲で検証してからコミットし、必要なら実行したテストや未確認事項も本文に記録する。
- 後から `git log` と `git show` で変更の流れをたどり、このメモと合わせて制作記事の経緯を整理できるようにする。

## リポジトリ名の経緯

| 候補 | 判定 |
|---|---|
| voice-fep | 同名・同コンセプトの先行リポジトリがあり回避 |
| **koe-fep** | **採用**。GitHub 上で空き。和風＋FEP、汎用設計（エンジン差し替え可）に合う名前 |
| ami-fep | AmiVoice 専用にする場合の案だったが、汎用設計にしたため不採用。商標を冠する誤認リスクも避けた |
| koe-pipe / hear-me | 実質空き / ありふれているため見送り |

## コンテスト情報

- [音声認識AmiVoice APIで仕事も暮らしもアップデート！つくってみた選手権](https://zenn.dev/contests/zennfes-autumn-2026-amivoice)（Zennfes Autumn 2026）
- 期間: 2026-11-02 〜 **2026-12-16**（記事公開 → 応募ボタン）
- 部門: 日常部門 / 業務部門（各 Amazon ギフト5万円、特別賞1万円×5）
- クーポン `H7rK2mQ8pL` で 11・12月は AmiVoice API が月10時間無償
- 記事の切り口（案）: 「汎用音声 FEP を設計し、最初のエンジンに AmiVoice を選んだ——決め手は単語登録」。
  voice-fep との比較では、公開情報で確認できる録音操作・認識方式・出力先を軸にする。
  koe-fep 単体の価値と、MultiRoleStudio と組み合わせた感情絵文字・複数 AI・音声応答の拡張価値を分けて紹介し、
  感情分析は本音の判定ではなく声の傾向を伝える補助情報として説明する。

## ロードマップ

- [ ] AmiVoice WebSocket ストリーミングクライアント（実キーで疎通確認）
- [ ] マイク取り込み（sounddevice、16kHz/16bit/mono）
- [ ] VAD ゲート（まずは音量ベース → webrtcvad / Silero）
- [ ] type アダプタ（ydotool）で MultiRoleStudioWeb に入力できることを確認
- [ ] 音声コマンド（そうしん → Enter）と単語登録
- [ ] stdout アダプタ（シェルパイプ）
- [ ] AmiVoice 非同期 HTTP v2 による発話単位の認識と感情分析
- [ ] 感情ルール辞書と、ルール不一致時の「付けない / 推測する」設定
- [ ] 感情絵文字の付与・コマンド除外・読み上げ向け除去の動作確認
- [ ] Zenn 記事（〜12/16）
- [ ] （将来）ローカル Whisper エンジン、clipboard / WebSocket 配信アダプタ
