"""AmiVoice API の WebSocket ストリーミング認識。

プロトコル（https://docs.amivoice.com/amivoice-api/manual/ を参照）:

- 接続: wss://acp-api.amivoice.com/v1/ （ログ保存なしは /v1/nolog/）
- 開始: テキストフレーム `s <音声フォーマット> <接続エンジン名> authorization=<APIキー>`
  例: `s LSB16K -a-general authorization=XXXX`
- 音声: バイナリフレーム `p` + PCM データ
- 終了: テキストフレーム `e`
- サーバーイベント（テキストフレームの先頭1文字）:
  `S` 発話始端 / `E` 発話終端 / `C` 認識処理開始 / `U` 途中結果(JSON) /
  `A` 確定結果(JSON) / `G` 付加情報 / `p`・`s`・`e` はコマンド応答（エラー時はメッセージ付き）

注意: ドキュメントに基づく実装で、実 API キーでの疎通確認はこれから。
"""

from __future__ import annotations

import json
import queue
import threading
from typing import Iterable, Iterator

from koe_fep.engine import EngineConfig

DEFAULT_ENDPOINT = "wss://acp-api.amivoice.com/v1/"
DEFAULT_GRAMMAR = "-a-general"
AUDIO_FORMAT = "LSB16K"  # 16kHz / 16bit / little-endian / mono

_END = object()


def parse_event(frame: str) -> tuple[str, str]:
    """サーバーのテキストフレームを（種別, 本文）に分ける。"""
    if not frame:
        return "", ""
    kind, _, payload = frame.partition(" ")
    return kind, payload


def final_text(payload: str) -> str:
    """確定結果（A イベント）の JSON から表示用テキストを取り出す。"""
    data = json.loads(payload)
    text = data.get("text")
    if isinstance(text, str):
        return text
    results = data.get("results") or []
    return "".join(str(r.get("text") or "") for r in results if isinstance(r, dict))


def start_command(config: EngineConfig) -> str:
    grammar = config.extras.get("grammar", DEFAULT_GRAMMAR)
    params = [AUDIO_FORMAT, grammar]
    # profileId と profileWords を両方使う場合、profileId が先（API 仕様）
    profile_id = config.extras.get("profileId", "")
    if profile_id:
        params.append(f"profileId={quote_value(profile_id)}")
    profile_words = config.extras.get("profileWords", "")
    if profile_words:
        params.append(f"profileWords={quote_value(profile_words)}")
    params.append(f"authorization={config.api_key}")
    return "s " + " ".join(params)


def quote_value(value: str) -> str:
    """s コマンドのパラメータ値。空白を含む場合はダブルクォートで囲む（API 仕様）。"""
    return f'"{value}"' if " " in value else value


class AmiVoiceRecognizer:
    """音声チャンクの列 → 確定テキストの列（Recognizer 実装）。

    websockets の同期クライアントを使い、送信スレッドと受信（本体）に分ける。
    """

    def __init__(self, config: EngineConfig) -> None:
        if not config.api_key:
            raise ValueError("AmiVoice の API キーが未設定です（環境変数 AMIVOICE_API_KEY）")
        self._config = config
        self._endpoint = config.extras.get("endpoint", DEFAULT_ENDPOINT)

    def stream(self, chunks: Iterable[bytes]) -> Iterator[str]:
        from websockets.sync.client import connect  # 遅延 import（テスト時に不要）

        with connect(self._endpoint) as ws:
            ws.send(start_command(self._config))
            ack_kind, ack = parse_event(str(ws.recv()))
            if ack_kind != "s" or ack:
                raise RuntimeError(f"AmiVoice セッション開始に失敗: {ack or ack_kind}")

            errors: queue.Queue = queue.Queue()

            def send_audio() -> None:
                try:
                    for chunk in chunks:
                        if chunk:
                            ws.send(b"p" + chunk)
                    ws.send("e")
                except Exception as exc:  # 受信側で報告する
                    errors.put(exc)

            sender = threading.Thread(target=send_audio, daemon=True)
            sender.start()
            completed = False
            try:
                while True:
                    kind, payload = parse_event(str(ws.recv()))
                    if kind == "A":
                        text = final_text(payload)
                        if text:
                            yield text
                    elif kind == "e":
                        if payload:
                            raise RuntimeError(f"AmiVoice エラー: {payload}")
                        completed = True
                        break
                    elif kind in ("p", "s") and payload:
                        raise RuntimeError(f"AmiVoice エラー: {payload}")
            finally:
                # 正常終了時だけ送信スレッドの後始末を待つ。Ctrl+C などの中断時は
                # マイク待ちでブロックしたままの場合があり、join で待つと
                # 終了が5秒遅れるため、デーモンスレッドに任せて即座に抜ける
                sender.join(timeout=5 if completed else 0.1)
            if not errors.empty():
                raise errors.get()
