"""キー注入アダプタ。フォーカス中のアプリへ直接テキストを打ち込む。

MultiRoleStudioWeb（ブラウザの入力欄）と MultiRoleStudio CLI（ターミナル）を
同じ仕組みで扱える。バックエンドは2種類を自動検出する:

- ydotool: uinput ベース。Wayland / X11 両対応だが、デーモンと権限設定が必要
- wtype: Wayland の virtual-keyboard プロトコル。wlroots 系コンポジタ
  （labwc / sway など）で動き、デーモン不要。GNOME では動かない
"""

from __future__ import annotations

import shutil
import subprocess

from koe_fep.outputs import match_command

ENTER_KEY = "28"  # Linux input event code: KEY_ENTER
BACKSPACE_KEY = "14"  # Linux input event code: KEY_BACKSPACE


class TypeOutput:
    def __init__(self, commands: dict[str, str] | None = None) -> None:
        if shutil.which("ydotool"):
            self._backend = "ydotool"
        elif shutil.which("wtype"):
            self._backend = "wtype"
        else:
            raise RuntimeError("ydotool / wtype が見つかりません（--output type に必要）")
        self._commands = commands
        # 最後の Enter 以降に打ち込んだ文字数。「もとい」の全消去に使う
        self._pending_chars = 0

    def emit(self, text: str) -> None:
        command = match_command(text, self._commands)
        if command == "enter":
            self._key_enter()
            self._pending_chars = 0
            return
        if command == "clear":
            self._clear_pending()
            return
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "type", "--", text], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-d", "20", text], check=True)
        self._pending_chars += len(text)

    def _key_enter(self) -> None:
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "key", f"{ENTER_KEY}:1", f"{ENTER_KEY}:0"], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-k", "Return"], check=True)

    def _clear_pending(self) -> None:
        """「もとい」: 未送信分（最後の Enter 以降に打った文字）を BackSpace で全消去する。"""
        count = self._pending_chars
        if count <= 0:
            return
        if self._backend == "ydotool":
            keys = [f"{BACKSPACE_KEY}:1", f"{BACKSPACE_KEY}:0"] * count
            subprocess.run(["ydotool", "key", *keys], check=True)
        else:
            backspaces = ["-k", "BackSpace"] * count
            subprocess.run(self._wtype_prefix() + backspaces, check=True)
        self._pending_chars = 0

    @staticmethod
    def _wtype_prefix() -> list[str]:
        """wtype の取りこぼし対策プレフィックス。

        - 開始前の待機(-s): 仮想キーボードのキーマップ適用前にキーが届く競合を避ける
        - ダミーの Shift 単独打鍵: Chrome は新しい仮想キーボードからの最初のキーを
          捨てることがあるため、無害な Shift に肩代わりさせる（実測で確認）
        - キー間 20ms(-d): 高速打鍵でのアプリ側の取りこぼしを避ける
        """
        return ["wtype", "-s", "300", "-P", "Shift_L", "-p", "Shift_L", "-s", "100"]
