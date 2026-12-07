"""出力アダプタ。確定テキストをどこへどう流すかだけを担う。"""

from __future__ import annotations

from typing import Callable, Protocol


class Output(Protocol):
    def emit(self, text: str) -> None: ...


# 音声コマンド（正規化後の完全一致）。コマンド語の誤認識は AmiVoice の単語登録で抑える
COMMANDS = {
    "そうしん": "enter",
    "送信": "enter",
    "もとい": "clear",  # 未送信の入力を全消去（type モード。素の認識では化けるため単語登録が前提）
}


def normalize(text: str) -> str:
    """コマンド判定用の正規化。前後の空白と文末の句読点を落とす。"""
    return text.strip().strip("。、．，!！?？ 　")


def match_command(text: str) -> str | None:
    return COMMANDS.get(normalize(text))


def create_output(name: str) -> "Output":
    if name == "stdout":
        from koe_fep.outputs.stdout import StdoutOutput

        return StdoutOutput()
    if name == "type":
        from koe_fep.outputs.typer import TypeOutput

        return TypeOutput()
    raise ValueError(f"未対応の出力: {name}（対応: type, stdout）")
