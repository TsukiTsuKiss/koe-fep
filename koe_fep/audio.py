"""マイク取り込み（16kHz / 16bit / mono）。sounddevice は使う時だけ import する。"""

from __future__ import annotations

import queue
from typing import Iterator

CHUNK_MS = 100


def microphone_chunks(sample_rate: int = 16000) -> Iterator[bytes]:
    """マイクから PCM チャンク（CHUNK_MS ごと）を無限に生み出す。Ctrl+C で止める。"""
    import sounddevice as sd

    frames = sample_rate * CHUNK_MS // 1000
    buffer: queue.Queue[bytes] = queue.Queue()

    def callback(indata, _frames, _time, status) -> None:
        if status:
            print(f"[warn] マイク: {status}", flush=True)
        buffer.put(bytes(indata))

    with sd.RawInputStream(
        samplerate=sample_rate,
        blocksize=frames,
        channels=1,
        dtype="int16",
        callback=callback,
    ):
        while True:
            yield buffer.get()
