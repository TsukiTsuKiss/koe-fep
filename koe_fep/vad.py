"""VAD ゲート — 無音区間をローカルで切り、API へ送る音声時間（課金対象）を節約する。

まずは音量（RMS）ベースの素朴な実装。将来 webrtcvad / Silero VAD に差し替える。
発話の切れ目の厳密な検出はエンジン側（AmiVoice の発話区間検出）に任せ、
ここでは「明らかな無音を送らない」ことだけを狙う。
"""

from __future__ import annotations

import array
from typing import Iterable, Iterator


def rms(chunk: bytes) -> int:
    """16bit PCM チャンクの RMS（audioop は 3.13 で削除されたため自前で計算）。"""
    usable = len(chunk) // 2 * 2
    if not usable:
        return 0
    samples = array.array("h")
    samples.frombytes(chunk[:usable])
    return int((sum(s * s for s in samples) / len(samples)) ** 0.5)


def gate(
    chunks: Iterable[bytes],
    *,
    threshold: int = 300,
    hangover_chunks: int = 10,
) -> Iterator[bytes]:
    """声がある区間（とその直後 hangover_chunks 個）だけを通す。

    hangover は語尾や短いポーズで途切れないための余韻。
    """
    remaining = 0
    for chunk in chunks:
        if rms(chunk) >= threshold:
            remaining = hangover_chunks
        if remaining > 0:
            remaining -= 1
            yield chunk
