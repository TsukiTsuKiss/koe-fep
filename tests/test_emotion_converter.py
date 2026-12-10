"""感情コンバーターと VOICEVOX ENGINE 間の試作インターフェース。"""

import io
import json
import os
import termios
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from emotion_converter.converter import main


@pytest.fixture
def voicevox_server():
    calls = []
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x00" * 10)
    audio = buffer.getvalue()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            url = urlsplit(self.path)
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            calls.append((url.path, parse_qs(url.query), body))
            if url.path == "/audio_query":
                result = json.dumps({
                    "speedScale": 1.0,
                    "intonationScale": 1.0,
                    "pitchScale": 0.0,
                    "accent_phrases": [],
                }).encode()
            elif url.path == "/synthesis":
                result = audio
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls, audio
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("mode", "speed", "intonation", "display"),
    [
        ("neutral", 1.0, 1.0, "こんにちは😅"),
        ("amplify", 1.1, 1.3, "こんにちは😅❗"),
        ("suppress", 0.95, 0.6, "こんにちは😅"),
    ],
)
def test_cli_synthesizes_original_text_with_selected_mode(
    voicevox_server, tmp_path, capsys, mode, speed, intonation, display
):
    endpoint, calls, audio = voicevox_server
    output = tmp_path / "voice.wav"
    assert main([
        "こんにちは😅", "--mode", mode, "--speaker", "2",
        "--url", endpoint, "--output", str(output),
    ]) == 0
    assert output.read_bytes() == audio
    assert f"表示: {display}" in capsys.readouterr().out
    assert calls[0][0:2] == ("/audio_query", {"text": ["こんにちは😅"], "speaker": ["2"]})
    assert calls[1][0:2] == ("/synthesis", {"speaker": ["2"]})
    query = json.loads(calls[1][2])
    assert (query["speedScale"], query["intonationScale"], query["pitchScale"]) == (speed, intonation, 0.0)


def test_existing_output_is_not_overwritten(voicevox_server, tmp_path, capsys):
    endpoint, calls, _ = voicevox_server
    output = tmp_path / "voice.wav"
    output.write_bytes(b"existing")
    assert main(["こんにちは", "--url", endpoint, "--output", str(output)]) == 1
    assert output.read_bytes() == b"existing"
    assert calls == []
    assert "--overwrite" in capsys.readouterr().err


def test_overwrite_replaces_existing_file(voicevox_server, tmp_path):
    endpoint, _, audio = voicevox_server
    output = tmp_path / "voice.wav"
    output.write_bytes(b"existing")
    assert main(["こんにちは", "--url", endpoint, "--output", str(output), "--overwrite"]) == 0
    assert output.read_bytes() == audio


def test_play_uses_saved_wav(voicevox_server, tmp_path, monkeypatch):
    import subprocess

    endpoint, _, _ = voicevox_server
    output = tmp_path / "voice.wav"
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, check, stdin: calls.append((args, check, stdin)))
    assert main(["こんにちは", "--url", endpoint, "--output", str(output), "--play"]) == 0
    assert calls == [(["aplay", "--", str(output)], True, subprocess.DEVNULL)]


def test_voicevox_connection_failure_is_reported(tmp_path, capsys, monkeypatch):
    import urllib.error
    import urllib.request

    def fail(*args, **kwargs):
        raise urllib.error.URLError("接続できません")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    output = tmp_path / "voice.wav"
    assert main(["こんにちは", "--output", str(output)]) == 1
    assert not output.exists()
    assert "VOICEVOX への通信に失敗" in capsys.readouterr().err


def test_failed_synthesis_does_not_replace_existing_file(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request

    def fail(*args, **kwargs):
        raise urllib.error.URLError("接続できません")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    output = tmp_path / "voice.wav"
    output.write_bytes(b"existing")
    assert main(["こんにちは", "--output", str(output), "--overwrite"]) == 1
    assert output.read_bytes() == b"existing"


@pytest.mark.parametrize(
    ("text", "speaker", "expected", "notice"),
    [
        ("こんにちは😤❗", 3, 7, "😤❗"),
        ("こんにちは🤫", 3, 22, "ささやき"),
        ("こんにちは🤫❗", 3, 22, "ささやき"),
        ("こんにちは🤫😤❗", 2, 6, "😤❗"),
        ("こんにちは😤", 0, 6, "ツンツン"),
        ("こんにちは😅", 3, 1, "あまあま"),
        ("こんにちは😅", 2, 0, "あまあま"),
        ("こんにちは🤔💦", 3, 5, "セクシー"),
        ("こんにちは🤔💦", 2, 4, "セクシー"),
        ("こんにちは🤫😅", 3, 1, "あまあま"),
        ("こんにちは😅", 8, 8, "対応するスタイルがありません"),
        ("こんにちは", 1, 1, None),
        ("こんにちは🤫", 8, 8, "対応するスタイルがありません"),
        ("こんにちは😤", 74, 74, "対応するスタイルがありません"),
    ],
)
def test_emoji_voice_matches_combinations_first_and_preserves_unsupported(text, speaker, expected, notice):
    from emotion_converter.converter import emoji_voice

    actual, message = emoji_voice(text, speaker)
    assert actual == expected
    if notice is None:
        assert message is None
    else:
        assert message is not None and notice in message


@pytest.mark.parametrize(("enabled", "expected_speaker"), [(False, "3"), (True, "7")])
def test_emoji_voice_is_opt_in_and_preserves_text(
    voicevox_server, tmp_path, capsys, enabled, expected_speaker
):
    endpoint, calls, _ = voicevox_server
    args = [
        "こんにちは😤❗", "--speaker", "3", "--url", endpoint,
        "--output", str(tmp_path / "voice.wav"),
    ]
    if enabled:
        args.append("--emoji-voice")
    assert main(args) == 0
    assert calls[0][1] == {"text": ["こんにちは😤❗"], "speaker": [expected_speaker]}
    captured = capsys.readouterr()
    assert "読み上げ: こんにちは😤❗" in captured.out
    assert ("絵文字 😤❗: ずんだもん／ツンツン" in captured.err) == enabled


def test_voice_selector_changes_only_valid_codes_and_restores_terminal(capsys):
    from emotion_converter.converter import VoiceSelector

    master, slave = os.openpty()
    original = termios.tcgetattr(slave)
    try:
        with VoiceSelector(slave, 3) as selector:
            os.write(master, b"1")
            time.sleep(0.05)
            assert selector.speaker() == 3
            os.write(master, b"2")
            deadline = time.monotonic() + 2
            while selector.speaker() != 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert selector.speaker() == 1
            os.write(master, b"22")
            deadline = time.monotonic() + 2
            while selector.speaker() != 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert selector.speaker() == 0

            os.write(master, b"32")
            output = ""
            deadline = time.monotonic() + 2
            while "未対応の組み合わせ: 32" not in output and time.monotonic() < deadline:
                output += capsys.readouterr().err
                time.sleep(0.01)
            assert "未対応の組み合わせ: 32" in output
            assert selector.speaker() == 0
        assert termios.tcgetattr(slave) == original
        with pytest.raises(RuntimeError, match="終了テスト"):
            with VoiceSelector(slave, 3):
                raise RuntimeError("終了テスト")
        assert termios.tcgetattr(slave) == original
    finally:
        os.close(master)
        os.close(slave)


def test_interactive_pipeline_uses_voice_at_each_utterance(voicevox_server, tmp_path, monkeypatch):
    import contextlib
    import sys

    import emotion_converter.converter as converter

    endpoint, calls, _ = voicevox_server
    output = tmp_path / "voice.wav"

    class FakeTerminal:
        def fileno(self):
            return 0

    class FakeSelector:
        current = 3

        def __init__(self, fd, speaker):
            assert speaker == 3

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def speaker(self):
            return self.current

    class Input:
        def isatty(self):
            return False

        def __iter__(self):
            yield "こんにちは\n"
            FakeSelector.current = 2
            yield "次の発話\n"

    monkeypatch.setattr(converter, "open", lambda *args, **kwargs: contextlib.nullcontext(FakeTerminal()), raising=False)
    monkeypatch.setattr(converter, "VoiceSelector", FakeSelector)
    monkeypatch.setattr(sys, "stdin", Input())
    assert main([
        "--interactive", "--speaker", "3", "--url", endpoint,
        "--output", str(output), "--overwrite",
    ]) == 0
    queries = [query for path, query, _ in calls if path == "/audio_query"]
    assert queries == [
        {"text": ["こんにちは"], "speaker": ["3"]},
        {"text": ["次の発話"], "speaker": ["2"]},
    ]


def test_interactive_emoji_changes_only_current_utterance(voicevox_server, tmp_path, monkeypatch):
    import contextlib
    import sys

    import emotion_converter.converter as converter

    endpoint, calls, _ = voicevox_server

    class FakeTerminal:
        def fileno(self):
            return 0

    class FakeSelector:
        def __init__(self, fd, speaker):
            self.value = speaker

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def speaker(self):
            return self.value

    monkeypatch.setattr(converter, "open", lambda *args, **kwargs: contextlib.nullcontext(FakeTerminal()), raising=False)
    monkeypatch.setattr(converter, "VoiceSelector", FakeSelector)
    monkeypatch.setattr(sys, "stdin", io.StringIO("声🤫\n次の声\n"))
    assert main([
        "--interactive", "--emoji-voice", "--speaker", "3", "--url", endpoint,
        "--output", str(tmp_path / "voice.wav"), "--overwrite",
    ]) == 0
    queries = [query for path, query, _ in calls if path == "/audio_query"]
    assert queries == [
        {"text": ["声🤫"], "speaker": ["22"]},
        {"text": ["次の声"], "speaker": ["3"]},
    ]
