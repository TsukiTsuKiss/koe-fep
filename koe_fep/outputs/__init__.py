"""出力アダプタ。確定テキストをどこへどう流すかだけを担う。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol


class Output(Protocol):
    def emit(self, text: str) -> None: ...

    def is_command(self, text: str) -> bool: ...


# 音声コマンドの既定語彙（正規化後の完全一致で判定。単独発話＝操作、文中＝本文）。
# CLI の --cmd-enter / --cmd-clear で差し替えられる（例: 'エンター' や '改行'）。
# コマンド語の誤認識は AmiVoice の単語登録で抑える
DEFAULT_ENTER_WORDS = "そうしん,送信,どうぞ,エンター,Enter"
DEFAULT_CLEAR_WORDS = "キャンセル"
DEFAULT_CLEAR_LINE_WORDS = "もとい"
DEFAULT_BACKSPACE_WORDS = "バック"
DEFAULT_NEWLINE_WORDS = "改行"

SHELL_COMMANDS = {
    "shell_ls": ("一覧", "ls"),
    "shell_ls_l": ("一覧リスト", "ls -l"),
    "shell_ls_a": ("一覧全部", "ls -a"),
    "shell_df": ("ディスク確認", "df -h"),
    "shell_free": ("メモリ確認", "free -h"),
    "shell_pwd": ("現在地", "pwd"),
    "shell_date": ("日時", "date"),
    "shell_uptime": ("稼働時間", "uptime"),
    "shell_history": ("履歴", "history"),
    "shell_shutdown": ("シャットダウン", "sudo shutdown -h now"),
}


def normalize(text: str) -> str:
    """コマンド判定用の正規化。前後の空白と文末の句読点を落とし、英字の大小を無視する。

    外来語コマンドは認識表記が揺れる（実測: 同じ「えんたー」が「エンター」にも
    「Enter」にもなる）ため、大小文字の差は吸収する。
    """
    return text.strip().strip("。、．，!！?？ 　").casefold()


def build_commands(
    enter_words: str = DEFAULT_ENTER_WORDS,
    clear_words: str = DEFAULT_CLEAR_WORDS,
) -> dict[str, str]:
    """カンマ区切りのコマンド語彙から判定テーブルを作る。"""
    commands: dict[str, str] = {}
    for action, words in (("enter", enter_words), ("clear", clear_words)):
        for word in words.split(","):
            word = normalize(word)
            if word:
                commands[word] = action
    return commands


def build_edit_commands(
    enter_words: str | None = None,
    clear_words: str | None = None,
    config_path: str | None = None,
) -> dict[str, str]:
    """編集用のコマンド語を設定ファイルと CLI オプションから作る。"""
    commands, _ = build_command_bindings(enter_words, clear_words, config_path)
    return commands


def build_command_bindings(
    enter_words: str | None = None,
    clear_words: str | None = None,
    config_path: str | None = None,
    *,
    type_output: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """通常時とコマンドモードの語彙をそれぞれ検証する。"""
    words = {
        "enter": DEFAULT_ENTER_WORDS.split(","),
        "clear": DEFAULT_CLEAR_WORDS.split(","),
        "clear_line": DEFAULT_CLEAR_LINE_WORDS.split(","),
        "backspace": DEFAULT_BACKSPACE_WORDS.split(","),
        "newline": DEFAULT_NEWLINE_WORDS.split(","),
        "mode_enter": ["コマンドモード", "コマンド・モード"],
        "mode_exit": ["終了"],
        "up": ["上"],
        "down": ["下"],
        "left": ["左"],
        "right": ["右"],
        "home": ["行頭"],
        "end": ["行末"],
        "delete": ["削除"],
        "shell_history_execute": ["実行"],
    }
    words.update({action: [word] for action, (word, _) in SHELL_COMMANDS.items()})
    enabled = {"enable_history_execute": False, "enable_shutdown": False}
    configured: set[str] = set()
    if config_path is not None:
        try:
            with Path(config_path).open(encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"コマンド設定ファイル {config_path} を読み込めません: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"コマンド設定ファイル {config_path} は JSON オブジェクトにしてください")
        for action, entries in data.items():
            if action in enabled:
                if not isinstance(entries, bool):
                    raise ValueError(f"コマンド設定ファイル {config_path}: {action} は true または false にしてください")
                enabled[action] = entries
                continue
            if action not in words:
                raise ValueError(f"コマンド設定ファイル {config_path}: 未対応の操作 {action}")
            if not isinstance(entries, list) or any(
                not isinstance(entry, str) or not normalize(entry) for entry in entries
            ):
                raise ValueError(f"コマンド設定ファイル {config_path}: {action} は空でない文字列の配列にしてください")
            words[action] = entries
            configured.add(action)

    if any(normalize(word) == "件" for word in words["shell_history_execute"]):
        raise ValueError("shell_history_execute に履歴表示の接尾語「件」は指定できません")

    if not enabled["enable_history_execute"]:
        words["shell_history_execute"] = []
    if not enabled["enable_shutdown"]:
        words["shell_shutdown"] = []

    for action, override in (("enter", enter_words), ("clear", clear_words)):
        if override is not None:
            words[action] = [word for word in override.split(",") if normalize(word)]
            configured.add(action)

    # 既存の --cmd-enter "改行" などを、新しい既定コマンドより優先する。
    explicit = {
        normalize(word)
        for action in ("enter", "clear") if action in configured
        for word in words[action]
    }
    for action in ("clear_line", "backspace", "newline", "mode_enter"):
        if action not in configured:
            words[action] = [word for word in words[action] if normalize(word) not in explicit]

    explicit_mode = {
        normalize(word)
        for action in ("enter", "backspace", "newline") if action in configured
        for word in words[action]
    }
    for action in ("mode_exit", "up", "down", "left", "right", "home", "end", "delete", *SHELL_COMMANDS):
        if action not in configured:
            words[action] = [word for word in words[action] if normalize(word) not in explicit_mode]

    def make_mapping(actions: tuple[str, ...]) -> dict[str, str]:
        commands: dict[str, str] = {}
        for action in actions:
            for entry in words[action]:
                word = normalize(entry)
                if word in commands and commands[word] != action:
                    raise ValueError(f"コマンド語 {entry!r} が複数の操作に指定されています")
                commands[word] = action
        return commands

    normal_actions = ("enter", "clear", "clear_line", "backspace", "newline")
    if type_output:
        normal_actions += ("mode_enter",)
    commands = make_mapping(normal_actions)
    mode_commands = make_mapping((
        "mode_exit", "enter", "clear", "clear_line", "backspace", "newline", "up", "down",
        "left", "right", "home", "end", "delete", "shell_history_execute", *SHELL_COMMANDS,
    ))
    if type_output and words["mode_enter"] and not words["mode_exit"]:
        raise ValueError("コマンドモードを使うには mode_exit を指定してください")
    return commands, mode_commands


COMMANDS = build_edit_commands()


def match_command(text: str, commands: dict[str, str] | None = None) -> str | None:
    return (commands if commands is not None else COMMANDS).get(normalize(text))


def create_output(
    name: str,
    commands: dict[str, str] | None = None,
    confirm: bool = False,
    mode_commands: dict[str, str] | None = None,
) -> "Output":
    if name == "stdout":
        from koe_fep.outputs.stdout import StdoutOutput

        return StdoutOutput(commands, buffered=confirm)
    if name == "type":
        from koe_fep.outputs.typer import TypeOutput

        return TypeOutput(commands, mode_commands)
    raise ValueError(f"未対応の出力: {name}（対応: type, stdout）")
