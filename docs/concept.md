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

類似ツールに [t-sumita/voice-fep](https://github.com/t-sumita/voice-fep)（2026-11、Gemini + ローカル Whisper、Windows 常駐型）がある。
また systemwide 音声ディクテーションのジャンル自体は確立している（superwhisper、OpenWhispr、vocalinux、Talon Voice など。ほぼ Whisper 系）。

koe-fep の違い:

1. **ハンズフリー**: 先行 voice-fep は push-to-talk（キーを押している間だけ録音）。koe-fep は手を使わない。
   発話区間の検出はエンジン側（AmiVoice のストリーミング認識）に任せる。
2. **AmiVoice を最初のエンジンにする**: 日本語特化・固有名詞に強い・**単語登録（ユーザー辞書）**が核。
   Whisper 系にない機能で、MultiRoleStudio の読み辞書で誤読と格闘してきた経験がそのまま活きる。
3. **Linux / シェル指向**: stdout へのパイプ、キー注入（ydotool）など、アダプタ式の出力。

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

## 最初の目標

1. MultiRoleStudioWeb / MultiRoleStudio（CLI）のチャット入力をハンズフリーで行えること。
2. その次にシェル入力（stdout アダプタ、またはターミナルへのキー注入）。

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
  先行事例（voice-fep ほか）に言及した上で、ハンズフリー・単語登録・Linux/シェルの違いを示す。

## ロードマップ

- [ ] AmiVoice WebSocket ストリーミングクライアント（実キーで疎通確認）
- [ ] マイク取り込み（sounddevice、16kHz/16bit/mono）
- [ ] VAD ゲート（まずは音量ベース → webrtcvad / Silero）
- [ ] type アダプタ（ydotool）で MultiRoleStudioWeb に入力できることを確認
- [ ] 音声コマンド（そうしん → Enter）と単語登録
- [ ] stdout アダプタ（シェルパイプ）
- [ ] Zenn 記事（〜12/16）
- [ ] （将来）ローカル Whisper エンジン、clipboard / WebSocket 配信アダプタ
