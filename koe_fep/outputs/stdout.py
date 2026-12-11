"""標準出力アダプタ。確定テキストを 1 行ずつ出す（シェルパイプ用）。

確定方式（buffered=True、CLI の --confirm）では発話を内部に溜め、
「そうしん」でまとめて出力する。「もとい」は現在行を、「キャンセル」は全文を捨てる。
送信済みのバイトはパイプ先から取り消せないため、出す前に取り消すこの方式でのみ
訂正コマンドが機能する。既定は即時出力（コマンド語もそのまま出力される）。
"""

from __future__ import annotations

from koe_fep.outputs import match_command


class StdoutOutput:
    def __init__(self, commands: dict[str, str] | None = None, buffered: bool = False) -> None:
        self._commands = commands
        self._buffered = buffered
        self._buffer = ""

    def is_command(self, text: str) -> bool:
        return match_command(text, self._commands) is not None

    def emit(self, text: str) -> None:
        if not self._buffered:
            print(text, flush=True)
            return
        command = match_command(text, self._commands)
        if command == "enter":
            if self._buffer:
                print(self._buffer, flush=True)
                self._buffer = ""
            return
        if command == "clear":
            self._buffer = ""
            return
        if command == "clear_line":
            prefix, separator, _ = self._buffer.rpartition("\n")
            self._buffer = prefix + separator
            return
        if command == "backspace":
            self._buffer = self._buffer[:-1]
            return
        if command == "newline":
            self._buffer += "\n"
            return
        self._buffer += text
