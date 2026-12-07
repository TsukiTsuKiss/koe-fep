"""出力アダプタ。確定テキストをどこへどう流すかだけを担う。"""

from __future__ import annotations

from typing import Protocol


class Output(Protocol):
    def emit(self, text: str) -> None: ...


# 音声コマンドの既定語彙（正規化後の完全一致で判定。単独発話＝操作、文中＝本文）。
# CLI の --cmd-enter / --cmd-clear で差し替えられる（例: 'エンター' や '改行'）。
# コマンド語の誤認識は AmiVoice の単語登録で抑える
DEFAULT_ENTER_WORDS = "そうしん,送信,どうぞ"
DEFAULT_CLEAR_WORDS = "もとい,キャンセル"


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


COMMANDS = build_commands()


def match_command(text: str, commands: dict[str, str] | None = None) -> str | None:
    return (commands if commands is not None else COMMANDS).get(normalize(text))


def create_output(
    name: str,
    commands: dict[str, str] | None = None,
    confirm: bool = False,
) -> "Output":
    if name == "stdout":
        from koe_fep.outputs.stdout import StdoutOutput

        return StdoutOutput(commands, buffered=confirm)
    if name == "type":
        from koe_fep.outputs.typer import TypeOutput

        return TypeOutput(commands)
    raise ValueError(f"未対応の出力: {name}（対応: type, stdout）")
