"""標準出力アダプタ。確定テキストを 1 行ずつ出す（シェルパイプ用）。"""

from __future__ import annotations


class StdoutOutput:
    def emit(self, text: str) -> None:
        print(text, flush=True)
