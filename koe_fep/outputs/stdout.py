"""標準出力アダプタ。確定テキストを 1 行ずつ出す（シェルパイプ用）。

確定方式（buffered=True、CLI の --confirm）では発話を内部に溜め、
「そうしん」で初めて1行にまとめて出力する。「もとい」はバッファを捨てる。
送信済みのバイトはパイプ先から取り消せないため、出す前に取り消すこの方式でのみ
訂正コマンドが機能する。既定は即時出力（コマンド語もそのまま出力される）。
"""

from __future__ import annotations

from koe_fep.outputs import match_command


class StdoutOutput:
    def __init__(self, commands: dict[str, str] | None = None, buffered: bool = False) -> None:
        self._commands = commands
        self._buffered = buffered
        self._buffer: list[str] = []

    def emit(self, text: str) -> None:
        if not self._buffered:
            print(text, flush=True)
            return
        command = match_command(text, self._commands)
        if command == "enter":
            if self._buffer:
                print("".join(self._buffer), flush=True)
                self._buffer = []
            return
        if command == "clear":
            self._buffer = []
            return
        self._buffer.append(text)
