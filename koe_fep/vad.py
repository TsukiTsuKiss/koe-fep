"""VAD ゲート — 無音区間をローカルで切り、API へ送る音声時間（課金対象）を節約する。

まずは音量（RMS）ベースの素朴な実装。将来 webrtcvad / Silero VAD に差し替える。
発話の切れ目の厳密な検出はエンジン側（AmiVoice の発話区間検出）に任せ、
ここでは「明らかな無音を送らない」ことだけを狙う。
"""

from __future__ import annotations

import array
from collections import deque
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
    preroll_chunks: int = 3,
) -> Iterator[bytes]:
    """声がある区間（とその前後の余白）だけを通す。

    hangover は語尾や短いポーズで途切れないための余韻。
    preroll は発話の立ち上がりを失わないための先行バッファ。
    RMS がしきい値を超えた時点より前の音（子音の立ち上がりなど）が
    欠ける「頭切れ」を防ぐため、無音中も直近 preroll_chunks 個を保持し、
    声を検出したらそれらを先に流す。
    """
    preroll: deque[bytes] = deque(maxlen=max(preroll_chunks, 0))
    remaining = 0
    for chunk in chunks:
        if rms(chunk) >= threshold:
            if remaining == 0:
                yield from preroll
                preroll.clear()
            remaining = hangover_chunks
        if remaining > 0:
            remaining -= 1
            yield chunk
        else:
            preroll.append(chunk)


def utterances(
    chunks: Iterable[bytes],
    *,
    threshold: int = 300,
    hangover_chunks: int = 10,
    preroll_chunks: int = 3,
) -> Iterator[bytes]:
    """音量ベースで発話を区切り、先行音と語尾の余韻を含む PCM を返す。"""
    preroll: deque[bytes] = deque(maxlen=max(preroll_chunks, 0))
    buffered: list[bytes] = []
    silence = 0
    hangover = max(hangover_chunks, 1)

    for chunk in chunks:
        if not buffered:
            if rms(chunk) >= threshold:
                buffered.extend(preroll)
                buffered.append(chunk)
                preroll.clear()
            else:
                preroll.append(chunk)
            continue

        buffered.append(chunk)
        if rms(chunk) >= threshold:
            silence = 0
        else:
            silence += 1
            if silence >= hangover:
                yield b"".join(buffered)
                buffered.clear()
                silence = 0
                preroll.clear()

    if buffered:
        yield b"".join(buffered)
