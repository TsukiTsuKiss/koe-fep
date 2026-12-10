"""認識エンジンの抽象。

設計は汎用、実装は専用（docs/concept.md）。
エンジンは「音声チャンク（16kHz/16bit/mono PCM）の列を受け取り、
確定テキストを順に生み出す」ことだけを約束する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Iterator, Protocol


@dataclass(frozen=True)
class EngineConfig:
    """エンジン共通の設定。エンジン固有の値は extras に入れる。"""

    api_key: str = ""
    sample_rate: int = 16000
    extras: dict[str, str] = field(default_factory=dict)


class Recognizer(Protocol):
    """音声チャンクの列 → 確定テキストの列。

    実装は、入力イテレータが尽きたら残りの確定結果を吐き切って終了する。
    """

    def stream(self, chunks: Iterable[bytes]) -> Iterator[str]: ...


class UtteranceRejected(RuntimeError):
    """発話単位の認識が拒否され、次の発話は処理できる。"""


@dataclass(frozen=True)
class RecognitionTiming:
    """発話単位の認識で測定したクライアント側の待ち時間。"""

    submission_seconds: float
    polling_seconds: float
    polling_request_seconds: float
    polling_sleep_seconds: float
    polling_requests: int


@dataclass(frozen=True)
class RecognitionResult:
    """発話単位の認識結果と、感情分析の生セグメント。"""

    text: str
    sentiment_segments: tuple[dict[str, int | float], ...]
    timing: RecognitionTiming | None = None


class UtteranceRecognizer(Protocol):
    """発話音声 → 認識結果と感情分析セグメント。"""

    def recognize(self, audio: bytes) -> RecognitionResult: ...


def create_recognizer(engine: str, config: EngineConfig) -> Recognizer:
    """エンジン名から認識器を作る。依存ライブラリは使う時だけ import する。"""
    if engine == "amivoice":
        from koe_fep.engines.amivoice import AmiVoiceRecognizer

        return AmiVoiceRecognizer(config)
    raise ValueError(f"未対応のエンジン: {engine}（対応: amivoice）")


def create_utterance_recognizer(engine: str, config: EngineConfig) -> UtteranceRecognizer:
    """発話単位の認識エンジンを作る。"""
    if engine == "amivoice-async":
        from koe_fep.engines.amivoice_async import AmiVoiceAsyncRecognizer

        return AmiVoiceAsyncRecognizer(config)
    raise ValueError(f"未対応の発話単位認識エンジン: {engine}（対応: amivoice-async）")
