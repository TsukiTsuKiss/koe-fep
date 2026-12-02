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


def create_recognizer(engine: str, config: EngineConfig) -> Recognizer:
    """エンジン名から認識器を作る。依存ライブラリは使う時だけ import する。"""
    if engine == "amivoice":
        from koe_fep.engines.amivoice import AmiVoiceRecognizer

        return AmiVoiceRecognizer(config)
    raise ValueError(f"未対応のエンジン: {engine}（対応: amivoice）")
