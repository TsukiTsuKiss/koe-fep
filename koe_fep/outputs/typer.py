"""キー注入アダプタ（ydotool）。フォーカス中のアプリへ直接テキストを打ち込む。

MultiRoleStudioWeb（ブラウザの入力欄）と MultiRoleStudio CLI（ターミナル）を
同じ仕組みで扱える。Wayland / X11 の両方で動く ydotool を使う。
"""

from __future__ import annotations

import shutil
import subprocess

from koe_fep.outputs import match_command

ENTER_KEY = "28"  # Linux input event code: KEY_ENTER


class TypeOutput:
    def __init__(self) -> None:
        if shutil.which("ydotool") is None:
            raise RuntimeError("ydotool が見つかりません（--output type に必要）")

    def emit(self, text: str) -> None:
        command = match_command(text)
        if command == "enter":
            self._key_enter()
            return
        subprocess.run(["ydotool", "type", "--", text], check=True)

    def _key_enter(self) -> None:
        subprocess.run(["ydotool", "key", f"{ENTER_KEY}:1", f"{ENTER_KEY}:0"], check=True)
