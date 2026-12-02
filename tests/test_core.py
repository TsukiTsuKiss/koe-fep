"""純粋ロジック（プロトコル解析・VAD・コマンド判定）のテスト。API やマイクは使わない。"""

import json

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


def test_vad_gate_drops_silence_and_keeps_hangover() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    chunks = [silent, loud, silent, silent, silent]
    passed = list(gate(iter(chunks), threshold=300, hangover_chunks=2))
    # 無音の先頭は落ち、声の後は hangover 分だけ通る
    assert passed == [loud, silent]
    assert rms(silent) == 0
    assert rms(loud) == 1000


def test_match_command_normalizes_punctuation() -> None:
    assert match_command("そうしん。") == "enter"
    assert match_command("送信") == "enter"
    assert match_command("こんにちは") is None
