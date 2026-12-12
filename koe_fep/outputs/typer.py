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
import sys

from koe_fep.outputs import SHELL_COMMANDS, build_command_bindings, match_command, normalize

ENTER_KEY = "28"  # Linux input event code: KEY_ENTER
BACKSPACE_KEY = "14"  # Linux input event code: KEY_BACKSPACE
SHIFT_KEY = "42"  # Linux input event code: KEY_LEFTSHIFT
CTRL_KEY = "29"  # Linux input event code: KEY_LEFTCTRL

MODE_KEYS = {
    "up": ("Up", "103"),
    "down": ("Down", "108"),
    "left": ("Left", "105"),
    "right": ("Right", "106"),
    "home": ("Home", "102"),
    "end": ("End", "107"),
    "delete": ("Delete", "111"),
}

NUMBER_DIGITS = {**{str(n): n for n in range(10)}, **dict(zip("〇零一二三四五六七八九", (0, 0, *range(1, 10))))}
FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


def _history_number(text: str) -> int | None:
    text = "".join(text.split()).translate(FULLWIDTH_DIGITS)
    if not text:
        return None
    if all(char in NUMBER_DIGITS for char in text):
        digits = "".join(str(NUMBER_DIGITS[char]) for char in text).lstrip("0")
        return int(digits) if 0 < len(digits) <= 4 else None

    units = {"十": 10, "百": 100, "千": 1000}
    total = 0
    digit: int | None = None
    previous_unit = 10000
    for char in text:
        if char in NUMBER_DIGITS:
            if digit is not None or NUMBER_DIGITS[char] == 0:
                return None
            digit = NUMBER_DIGITS[char]
        elif char in units:
            unit = units[char]
            if unit >= previous_unit:
                return None
            total += (digit if digit is not None else 1) * unit
            digit = None
            previous_unit = unit
        else:
            return None
    number = total + (digit or 0)
    return number if 1 <= number <= 9999 else None


def _history_command(text: str, commands: dict[str, str]) -> str | None:
    text = normalize(text)
    prefixes = sorted((word for word, action in commands.items() if action == "shell_history"), key=len, reverse=True)
    suffixes = [("件", "history {}")]
    suffixes.extend((word, "!{}") for word, action in commands.items() if action == "shell_history_execute")
    suffixes.sort(key=lambda item: len(item[0]), reverse=True)
    for prefix in prefixes:
        if not text.startswith(prefix):
            continue
        rest = text[len(prefix):].strip()
        for suffix, template in suffixes:
            if rest.endswith(suffix):
                number = _history_number(rest[:-len(suffix)])
                if number is not None:
                    return template.format(number)
    return None


class TypeOutput:
    def __init__(
        self,
        commands: dict[str, str] | None = None,
        mode_commands: dict[str, str] | None = None,
    ) -> None:
        if shutil.which("ydotool"):
            self._backend = "ydotool"
        elif shutil.which("wtype"):
            self._backend = "wtype"
        else:
            raise RuntimeError("ydotool / wtype が見つかりません（--output type に必要）")
        defaults, mode_defaults = build_command_bindings(type_output=True)
        self._commands = commands if commands is not None else defaults
        if commands is not None and mode_commands is None:
            shared = {"enter", "clear", "clear_line", "backspace", "newline"}
            mode_defaults = {word: action for word, action in mode_defaults.items() if action not in shared}
            mode_defaults.update({word: action for word, action in commands.items() if action in shared})
        self._mode_commands = mode_commands if mode_commands is not None else mode_defaults
        self._command_mode = False
        self._pending_lines = [0]

    def is_command(self, text: str) -> bool:
        return self._command_mode or match_command(text, self._commands) is not None

    def emit(self, text: str) -> None:
        if self._command_mode:
            command = match_command(text, self._mode_commands)
            if command == "mode_exit":
                self._command_mode = False
                self._pending_lines = [0]
                print(
                    "koe-fep: 通常モードに戻りました"
                    "（切り替え前の入力は「もとい」「キャンセル」の対象外）",
                    file=sys.stderr,
                    flush=True,
                )
            elif command in MODE_KEYS:
                self._key_mode(command)
            elif command == "backspace":
                self._key_backspace()
            elif command == "newline":
                self._key_newline()
            elif command == "enter":
                self._key_enter()
            elif command in ("clear", "clear_line"):
                self._key_clear_command_line()
            elif command in SHELL_COMMANDS:
                shell_text = SHELL_COMMANDS[command][1]
                self._type_text(shell_text)
                print(f"koe-fep: 入力: {shell_text}（実行前に確認してください）", file=sys.stderr, flush=True)
            elif command is None and (shell_text := _history_command(text, self._mode_commands)) is not None:
                self._type_text(shell_text)
                print(f"koe-fep: 入力: {shell_text}（実行前に確認してください）", file=sys.stderr, flush=True)
            else:
                print(f"koe-fep: 未対応のコマンド: {text}", file=sys.stderr, flush=True)
            return

        command = match_command(text, self._commands)
        if command == "mode_enter":
            self._command_mode = True
            self._pending_lines = [0]
            print("koe-fep: コマンドモード（終了で通常モードに戻る）", file=sys.stderr, flush=True)
            return
        if command == "enter":
            self._key_enter()
            self._pending_lines = [0]
            return
        if command == "clear":
            self._clear_pending()
            return
        if command == "clear_line":
            self._clear_line()
            return
        if command == "backspace":
            self._key_backspace()
            if self._pending_lines[-1]:
                self._pending_lines[-1] -= 1
            elif len(self._pending_lines) > 1:
                self._pending_lines.pop()
            return
        if command == "newline":
            self._key_newline()
            self._pending_lines.append(0)
            return
        self._type_text(text)
        lines = text.split("\n")
        self._pending_lines[-1] += len(lines[0])
        self._pending_lines.extend(len(line) for line in lines[1:])

    def _type_text(self, text: str) -> None:
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "type", "--", text], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-d", "20", text], check=True)

    def _key_mode(self, command: str) -> None:
        name, code = MODE_KEYS[command]
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "key", f"{code}:1", f"{code}:0"], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-k", name], check=True)

    def _key_enter(self) -> None:
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "key", f"{ENTER_KEY}:1", f"{ENTER_KEY}:0"], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-k", "Return"], check=True)

    def _key_backspace(self) -> None:
        if self._backend == "ydotool":
            subprocess.run(["ydotool", "key", f"{BACKSPACE_KEY}:1", f"{BACKSPACE_KEY}:0"], check=True)
        else:
            subprocess.run(self._wtype_prefix() + ["-k", "BackSpace"], check=True)

    def _key_clear_command_line(self) -> None:
        if self._backend == "ydotool":
            subprocess.run(
                ["ydotool", "key", f"{CTRL_KEY}:1", "30:1", "30:0", "37:1", "37:0", f"{CTRL_KEY}:0"],
                check=True,
            )
        else:
            subprocess.run(
                self._wtype_prefix() + ["-M", "ctrl", "-k", "a", "-k", "k", "-m", "ctrl"],
                check=True,
            )

    def _key_newline(self) -> None:
        if self._backend == "ydotool":
            subprocess.run(
                ["ydotool", "key", f"{SHIFT_KEY}:1", f"{ENTER_KEY}:1", f"{ENTER_KEY}:0", f"{SHIFT_KEY}:0"],
                check=True,
            )
        else:
            subprocess.run(self._wtype_prefix() + ["-M", "shift", "-k", "Return", "-m", "shift"], check=True)

    def _clear_pending(self) -> None:
        count = sum(self._pending_lines) + len(self._pending_lines) - 1
        self._send_backspaces(count)
        self._pending_lines = [0]

    def _clear_line(self) -> None:
        self._send_backspaces(self._pending_lines[-1])
        self._pending_lines[-1] = 0

    def _send_backspaces(self, count: int) -> None:
        if count <= 0:
            return
        if self._backend == "ydotool":
            keys = [f"{BACKSPACE_KEY}:1", f"{BACKSPACE_KEY}:0"] * count
            subprocess.run(["ydotool", "key", *keys], check=True)
        else:
            backspaces = ["-k", "BackSpace"] * count
            subprocess.run(self._wtype_prefix() + backspaces, check=True)

    @staticmethod
    def _wtype_prefix() -> list[str]:
        """wtype の取りこぼし対策プレフィックス。

        - 開始前の待機(-s): 仮想キーボードのキーマップ適用前にキーが届く競合を避ける
        - ダミーの Shift 単独打鍵: Chrome は新しい仮想キーボードからの最初のキーを
          捨てることがあるため、無害な Shift に肩代わりさせる（実測で確認）
        - キー間 20ms(-d): 高速打鍵でのアプリ側の取りこぼしを避ける
        """
        return ["wtype", "-s", "300", "-P", "Shift_L", "-p", "Shift_L", "-s", "100"]
