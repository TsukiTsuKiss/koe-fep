"""純粋ロジック（プロトコル解析・VAD・コマンド判定）のテスト。API やマイクは使わない。"""

import json

import pytest

from koe_fep.engines.amivoice import final_text, parse_event, start_command
from koe_fep.engine import EngineConfig
from koe_fep.outputs import match_command
from koe_fep.vad import gate, rms


def test_parse_event_splits_kind_and_payload() -> None:
    assert parse_event('A {"text":"こんにちは"}') == ("A", '{"text":"こんにちは"}')
    assert parse_event("s") == ("s", "")
    assert parse_event("e error message") == ("e", "error message")


def test_final_text_prefers_top_level_text() -> None:
    assert final_text(json.dumps({"text": "こんにちは"})) == "こんにちは"
    payload = json.dumps({"results": [{"text": "こん"}, {"text": "にちは"}]})
    assert final_text(payload) == "こんにちは"


def test_start_command_includes_format_grammar_and_key() -> None:
    config = EngineConfig(api_key="KEY")
    assert start_command(config) == "s LSB16K -a-general authorization=KEY"
    custom = EngineConfig(api_key="KEY", extras={"grammar": "-a-medgeneral"})
    assert "-a-medgeneral" in start_command(custom)


def test_start_command_quotes_profile_words_and_orders_profile_id_first() -> None:
    config = EngineConfig(
        api_key="KEY",
        extras={"profileWords": "こえFEP こええふいーぴー|MyPedia まいぺでぃあ", "profileId": "test"},
    )
    command = start_command(config)
    # 空白を含む値はダブルクォートで囲む。profileId は profileWords より先（API 仕様）
    assert 'profileWords="こえFEP こええふいーぴー|MyPedia まいぺでぃあ"' in command
    assert command.index("profileId=test") < command.index("profileWords=")
    assert command.endswith("authorization=KEY")


def test_vad_gate_drops_silence_and_keeps_hangover() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    chunks = [silent, loud, silent, silent, silent]
    passed = list(gate(iter(chunks), threshold=300, hangover_chunks=2, preroll_chunks=0))
    # 無音の先頭は落ち、声の後は hangover 分だけ通る
    assert passed == [loud, silent]
    assert rms(silent) == 0
    assert rms(loud) == 1000


def test_vad_gate_preroll_keeps_speech_onset() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    quiet = (100).to_bytes(2, "little", signed=True) * 160  # しきい値未満の立ち上がり
    silent = b"\x00\x00" * 160
    # 長い無音の後に、小さな立ち上がり → 声
    chunks = [silent, silent, silent, quiet, loud, silent, silent, silent]
    passed = list(gate(iter(chunks), threshold=300, hangover_chunks=2, preroll_chunks=2))
    # 直近 preroll 2個（silent, quiet）が先頭に付き、立ち上がりが失われない
    assert passed == [silent, quiet, loud, silent]


def test_vad_gate_preroll_not_duplicated_within_utterance() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    # hangover 内の小休止では preroll を再送しない
    chunks = [loud, silent, loud, silent]
    passed = list(gate(iter(chunks), threshold=300, hangover_chunks=2, preroll_chunks=2))
    assert passed == [loud, silent, loud, silent]


def test_match_command_normalizes_punctuation() -> None:
    assert match_command("そうしん。") == "enter"
    assert match_command("送信") == "enter"
    assert match_command("どうぞ") == "enter"
    assert match_command("どうぞよろしく") is None
    assert match_command("もとい。") == "clear"
    assert match_command("キャンセル") == "clear"  # 実測3/3で安定。「もとい」誤認識時の代替
    assert match_command("こんにちは") is None
    assert match_command("メールを送信") is None  # 文中のコマンド語は発動しない


def test_build_profile_words_always_registers_command_words() -> None:
    from koe_fep.cli import build_profile_words
    from koe_fep.outputs import build_commands

    assert build_profile_words("") == "もとい もとい"
    assert build_profile_words("こえFEP こええふいーぴー") == "こえFEP こええふいーぴー|もとい もとい"
    # 「もとい」を使わない語彙に差し替えた場合は登録しない
    custom = build_commands("エンター", "取り消し")
    assert build_profile_words("", custom) == ""
    assert build_profile_words("a b", custom) == "a b"


def test_build_commands_custom_vocabulary() -> None:
    from koe_fep.outputs import build_commands, match_command

    custom = build_commands("エンター,Enter", "もとい")
    assert match_command("エンター。", custom) == "enter"
    assert match_command("Enter", custom) == "enter"
    assert match_command("ENTER", custom) == "enter"  # 英字の大小は無視（外来語の表記揺れ対策）
    assert match_command("もとい", custom) == "clear"
    # 差し替え後は既定語は反応しない
    assert match_command("そうしん", custom) is None


def test_type_output_motoi_clears_unsent_chars(monkeypatch) -> None:
    import koe_fep.outputs.typer as typer_mod

    monkeypatch.setattr(
        typer_mod.shutil, "which",
        lambda name: "/usr/bin/wtype" if name == "wtype" else None,
    )
    calls: list[list[str]] = []
    monkeypatch.setattr(typer_mod.subprocess, "run", lambda cmd, check: calls.append(list(cmd)))

    out = typer_mod.TypeOutput()
    out.emit("こんにちは")  # 5文字
    out.emit("テスト")  # 3文字
    out.emit("もとい")
    assert calls[-1].count("BackSpace") == 8  # 未送信分を全消去

    out.emit("もとい")  # 空の状態では何も送らない
    assert len(calls) == 3

    out.emit("やあ")  # 2文字
    out.emit("そうしん")  # Enter でカウンタがリセットされる
    out.emit("もとい")  # リセット後は消すものがない
    assert "Return" in calls[-1]
    assert not any("BackSpace" in c for c in calls[4:])


def test_stdout_confirm_buffers_until_enter(capsys) -> None:
    from koe_fep.outputs.stdout import StdoutOutput

    out = StdoutOutput(buffered=True)
    out.emit("こんにちは")
    out.emit("テストです")
    assert capsys.readouterr().out == ""  # 確定前は何も出さない
    out.emit("そうしん")
    assert capsys.readouterr().out == "こんにちはテストです\n"
    out.emit("そうしん")  # 空バッファでは何も出さない
    assert capsys.readouterr().out == ""

    out.emit("消される文")
    out.emit("もとい")  # バッファを破棄
    out.emit("残る文")
    out.emit("送信")
    assert capsys.readouterr().out == "残る文\n"


def test_stdout_immediate_mode_prints_everything(capsys) -> None:
    from koe_fep.outputs.stdout import StdoutOutput

    out = StdoutOutput()
    out.emit("こんにちは")
    out.emit("もとい")  # 既定ではコマンド語もそのまま出力（従来互換）
    assert capsys.readouterr().out == "こんにちは\nもとい\n"


def test_type_output_backend_detection(monkeypatch) -> None:
    import koe_fep.outputs.typer as typer_mod

    monkeypatch.setattr(
        typer_mod.shutil, "which",
        lambda name: "/usr/bin/ydotool" if name == "ydotool" else None,
    )
    assert typer_mod.TypeOutput()._backend == "ydotool"

    # ydotool が無ければ wtype にフォールバックする
    monkeypatch.setattr(
        typer_mod.shutil, "which",
        lambda name: "/usr/bin/wtype" if name == "wtype" else None,
    )
    assert typer_mod.TypeOutput()._backend == "wtype"

    monkeypatch.setattr(typer_mod.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError):
        typer_mod.TypeOutput()
