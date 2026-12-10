"""純粋ロジック（プロトコル解析・VAD・コマンド判定）のテスト。API やマイクは使わない。"""

import json

import pytest

from koe_fep.engines.amivoice import final_text, parse_event, start_command
from koe_fep.engine import EngineConfig
from koe_fep.outputs import match_command
from koe_fep.vad import gate, rms, utterances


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


def test_vad_utterances_keep_preroll_and_split_after_hangover() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    quiet = (100).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    chunks = [silent, quiet, loud, silent, silent, quiet, loud, silent, silent]

    utterance_audio = list(
        utterances(iter(chunks), threshold=300, hangover_chunks=2, preroll_chunks=2)
    )

    assert utterance_audio == [
        silent + quiet + loud + silent + silent,
        quiet + loud + silent + silent,
    ]


def test_vad_utterances_ignore_silence_and_flush_final_speech() -> None:
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160

    assert list(utterances(iter([silent, silent, loud]))) == [silent + silent + loud]


def test_async_amivoice_posts_wav_polls_and_returns_sentiment(monkeypatch) -> None:
    import koe_fep.engines.amivoice_async as async_mod

    requests = []
    responses = iter(
        [
            {"sessionid": "job-1", "text": "..."},
            {"status": "queued"},
            {
                "status": "completed",
                "text": "こんにちは",
                "sentiment_analysis": {
                    "segments": [{"starttime": 0, "endtime": 1000, "energy": 36, "content": 1.5}]
                },
            },
        ]
    )

    def fake_request_json(self, request):
        requests.append(request)
        return next(responses)

    monkeypatch.setattr(async_mod.AmiVoiceAsyncRecognizer, "_request_json", fake_request_json)
    monkeypatch.setattr(async_mod.time, "sleep", lambda _seconds: None)
    recognizer = async_mod.AmiVoiceAsyncRecognizer(
        EngineConfig(api_key="KEY"),
        poll_interval=0,
        job_timeout=1,
    )

    result = recognizer.recognize((1000).to_bytes(2, "little", signed=True) * 160)

    assert result.text == "こんにちは"
    assert result.sentiment_segments == (
        {"starttime": 0, "endtime": 1000, "energy": 36, "content": 1.5},
    )
    assert requests[0].get_method() == "POST"
    assert requests[0].get_header("Authorization") == "Bearer KEY"
    assert "sentimentAnalysis=True" in requests[0].data.decode("utf-8", errors="ignore")
    assert "loggingOptOut=True" in requests[0].data.decode("utf-8", errors="ignore")
    assert b"RIFF" in requests[0].data
    assert requests[1].full_url.endswith("/job-1")


def test_async_amivoice_measures_submission_and_polling(monkeypatch) -> None:
    import koe_fep.engines.amivoice_async as async_mod

    clock = [0.0]
    responses = iter([
        (0.4, {"sessionid": "job-1"}),
        (0.2, {"status": "queued"}),
        (0.3, {"status": "completed", "text": "こんにちは"}),
    ])

    def fake_request(self, request):
        elapsed, response = next(responses)
        clock[0] += elapsed
        return response

    def fake_sleep(seconds):
        clock[0] += seconds

    monkeypatch.setattr(async_mod.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(async_mod.time, "sleep", fake_sleep)
    monkeypatch.setattr(async_mod.AmiVoiceAsyncRecognizer, "_request_json", fake_request)
    recognizer = async_mod.AmiVoiceAsyncRecognizer(EngineConfig(api_key="KEY"))
    timing = recognizer.recognize(b"\x00\x00").timing

    assert timing is not None
    assert timing.submission_seconds == pytest.approx(0.4)
    assert timing.polling_seconds == pytest.approx(2.5)
    assert timing.polling_request_seconds == pytest.approx(0.5)
    assert timing.polling_sleep_seconds == pytest.approx(2.0)
    assert timing.polling_requests == 2


def test_async_amivoice_extracts_nested_result_segments() -> None:
    from koe_fep.engines.amivoice_async import _recognized_text

    payload = {
        "results": {
            "segments": [
                {"results": [{"text": "音声"}, {"text": "入力"}]},
                {"text": "テスト"},
            ]
        }
    }

    assert _recognized_text(payload) == "音声入力テスト"


def test_async_cli_rejects_no_vad(capsys) -> None:
    from koe_fep.cli import main

    assert main(["--engine", "amivoice-async", "--no-vad"]) == 1
    assert "--no-vad と併用できません" in capsys.readouterr().err


@pytest.mark.parametrize("show_timing", [False, True])
def test_async_cli_emits_recognition_and_sentiment_values(monkeypatch, capsys, show_timing) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult, RecognitionTiming

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    def fake_microphone_chunks(sample_rate: int):
        assert sample_rate == 16000
        return iter([loud, *([silent] * 10)])

    monkeypatch.setattr(audio_mod, "microphone_chunks", fake_microphone_chunks)

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            assert audio.startswith(loud)
            return RecognitionResult(
                "こんにちは",
                ({"starttime": 0, "endtime": 1000, "energy": 36, "content": 1.5},),
                RecognitionTiming(0.4, 2.5, 0.5, 2.0, 2),
            )

    def fake_create_recognizer(engine: str, config) -> FakeRecognizer:
        assert engine == "amivoice-async"
        assert config.api_key == "test-key"
        return FakeRecognizer()

    monkeypatch.setattr(cli_mod, "create_utterance_recognizer", fake_create_recognizer)

    args = ["--engine", "amivoice-async", "--output", "stdout"]
    if show_timing:
        args.append("--timing")
    assert cli_mod.main(args) == 0
    captured = capsys.readouterr()
    assert captured.out == "こんにちは\n"
    assert "感情分析 1 セグメント" in captured.err
    assert "ESAS[1] 0-1000ms: content=1.5, energy=36" in captured.err
    assert ("ジョブ登録=0.40秒 完了待ち=2.50秒 （確認2回・通信=0.50秒・待機=2.00秒）" in captured.err) == show_timing


def test_timing_requires_async_engine(capsys) -> None:
    from koe_fep.cli import main

    assert main(["--timing"]) == 1
    assert "--timing は --engine amivoice-async が必要です" in capsys.readouterr().err


@pytest.mark.parametrize("code, expected_return", [("o", 0), ("-", 1)])
def test_async_cli_continues_only_after_rejected_utterance(
    monkeypatch, capsys, code: str, expected_return: int
) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engines.amivoice_async import AmiVoiceAsyncRecognizer

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod, "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10), loud, *([silent] * 10)]),
    )
    responses = iter([
        {"code": code, "message": "recognition rejected"},
        {"sessionid": "job-1"},
        {"status": "completed", "text": "次の発話", "sentiment_analysis": {"segments": []}},
    ])
    requests = []

    def fake_request(self, request):
        requests.append(request)
        return next(responses)

    monkeypatch.setattr(AmiVoiceAsyncRecognizer, "_request_json", fake_request)

    assert cli_mod.main(["--engine", "amivoice-async", "--output", "stdout"]) == expected_return
    captured = capsys.readouterr()
    if code == "o":
        assert captured.out == "次の発話\n"
        assert "認識を拒否" in captured.err
        assert "recognition rejected" in captured.err
        assert len(requests) == 3
    else:
        assert captured.out == ""
        assert "ジョブ登録に失敗 (-)" in captured.err
        assert len(requests) == 1


@pytest.mark.parametrize(
    "error_message, rejected",
    [
        (
            "ERROR: Failed to transcribe in recognition process - amineth_result=0, "
            "amineth_code='o', amineth_message='recognition result is rejected because confidence is below the threshold'",
            True,
        ),
        ("ERROR: Failed to transcribe - amineth_code='other', amineth_message='failed'", False),
        ("ERROR: internal server failure", False),
    ],
)
def test_async_cli_handles_job_rejections_without_hiding_other_errors(
    monkeypatch, capsys, error_message: str, rejected: bool
) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engines.amivoice_async import AmiVoiceAsyncRecognizer

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod, "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10), loud, *([silent] * 10)]),
    )
    responses = iter([
        {"sessionid": "job-1"},
        {"status": "error", "error_message": error_message},
        {"sessionid": "job-2"},
        {"status": "completed", "text": "次の発話", "sentiment_analysis": {"segments": []}},
    ])
    monkeypatch.setattr(AmiVoiceAsyncRecognizer, "_request_json", lambda self, request: next(responses))

    assert cli_mod.main(["--engine", "amivoice-async", "--output", "stdout"]) == (0 if rejected else 1)
    captured = capsys.readouterr()
    assert error_message in captured.err
    if rejected:
        assert captured.out == "次の発話\n"
        assert "認識を拒否" in captured.err
    else:
        assert captured.out == ""
        assert "認識ジョブに失敗" in captured.err


def test_lively_emoji_uses_duration_weighted_thresholds() -> None:
    from koe_fep.sentiment import lively_emoji

    segments = (
        {"starttime": 0, "endtime": 1000, "energy": 20, "excitement": 16, "emo_cog": 120},
        {"starttime": 1000, "endtime": 2000, "energy": 30, "excitement": 20, "emo_cog": 160},
    )
    assert lively_emoji(segments) == "✨"
    shorter_high_segment = (segments[0], {**segments[1], "endtime": 1500})
    assert lively_emoji(shorter_high_segment) == ""


@pytest.mark.parametrize(
    "segments",
    [
        (),
        ({"starttime": 0, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160},),
        (
            {"starttime": 0, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160},
            {"starttime": 1000, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160},
        ),
        (
            {"starttime": 0, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160},
            {"starttime": 1000, "endtime": 2000, "energy": 30, "excitement": 20},
        ),
        (
            {"starttime": 0, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160},
            {"starttime": 1000, "endtime": 2000, "energy": float("nan"), "excitement": 20, "emo_cog": 160},
        ),
    ],
)
def test_lively_emoji_omits_incomplete_or_invalid_analysis(segments) -> None:
    from koe_fep.sentiment import lively_emoji

    assert lively_emoji(segments) == ""


def test_ojisan_emoji_uses_independent_weighted_thresholds() -> None:
    from koe_fep.sentiment import LivelyThresholds, ojisan_emoji

    segments = (
        {"starttime": 0, "endtime": 1000, "energy": 10, "excitement": 16,
         "anticipation": 20, "hesitation": 10, "uncertainty": 10, "stress": 20},
        {"starttime": 1000, "endtime": 3000, "energy": 25, "excitement": 19,
         "anticipation": 35, "hesitation": 25, "uncertainty": 16, "stress": 35},
    )
    thresholds = LivelyThresholds(
        energy=20, excitement=18, anticipation=30, hesitation=20, uncertainty=15, stress=30
    )
    assert ojisan_emoji(segments, thresholds) == "💪✨🎶😅💦"
    assert ojisan_emoji(segments[1:], thresholds) == "💪✨🎶😅🤔💦"
    assert ojisan_emoji((), thresholds) == ""
    assert ojisan_emoji((segments[0], {**segments[1], "stress": float("nan")}), thresholds) == ""
    assert ojisan_emoji((segments[0], {k: v for k, v in segments[1].items() if k != "stress"}), thresholds) == ""


def test_ojisan_emoji_adds_optional_emotion_rules() -> None:
    from koe_fep.sentiment import LivelyThresholds, ojisan_emoji

    segments = (
        {
            "starttime": 0,
            "endtime": 1000,
            "energy": 30,
            "excitement": 20,
            "anticipation": 30,
            "hesitation": 20,
            "uncertainty": 15,
            "stress": 30,
            "aggression": 35,
            "atmosphere": 4,
            "extreme_emotion": 20,
            "passionate": 25,
            "confidence": 20,
        },
    )
    thresholds = LivelyThresholds(
        aggression=30,
        atmosphere=3,
        extreme_emotion=15,
        passionate=20,
        confidence=20,
    )
    assert ojisan_emoji(segments, thresholds) == "💪✨🎶😅🤔💦😤🌤❗🔥👍"


def test_ojisan_suffix_selects_short_style() -> None:
    from koe_fep.sentiment import LivelyThresholds, ojisan_suffix

    segments = (
        {
            "starttime": 0,
            "endtime": 1000,
            "aggression": 35,
            "atmosphere": 0,
            "extreme_emotion": 20,
            "passionate": 0,
            "confidence": 10,
            "energy": 10,
            "excitement": 10,
            "anticipation": 0,
            "hesitation": 0,
            "uncertainty": 0,
            "stress": 10,
        },
    )
    assert ojisan_suffix(segments) == "だぞ！"


def test_ojisan_emotion_amplify_uses_stronger_suffix_and_marker() -> None:
    from koe_fep.sentiment import LivelyThresholds, ojisan_emoji, ojisan_intensity, ojisan_suffix

    segments = (
        {
            "starttime": 0,
            "endtime": 1000,
            "aggression": 35,
            "atmosphere": 0,
            "extreme_emotion": 20,
            "passionate": 25,
            "confidence": 10,
            "energy": 30,
            "excitement": 25,
            "anticipation": 0,
            "hesitation": 0,
            "uncertainty": 0,
            "stress": 10,
        },
    )
    thresholds = LivelyThresholds()
    assert ojisan_intensity(segments, thresholds) == "high"
    assert ojisan_suffix(segments, thresholds, amplify=True) == "だぞ！！"
    assert ojisan_emoji(segments, thresholds, amplify=True).endswith("‼️")


def test_emotion_amplify_requires_ojisan(capsys) -> None:
    from koe_fep.cli import main

    assert main([
        "--engine", "amivoice-async",
        "--emoji-mode", "none",
        "--emotion-amplify",
    ]) == 1
    assert "--emotion-amplify は --emoji-mode ojisan と併用してください" in capsys.readouterr().err


def test_emotion_suppress_requires_ojisan(capsys) -> None:
    from koe_fep.cli import main

    assert main([
        "--engine", "amivoice-async",
        "--emoji-mode", "none",
        "--emotion-suppress",
    ]) == 1
    assert "--emotion-suppress は --emoji-mode ojisan と併用してください" in capsys.readouterr().err


def test_async_cli_emotion_suppress_outputs_plain_text(monkeypatch, capsys) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod,
        "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10)]),
    )
    segments = (
        {
            "starttime": 0,
            "endtime": 1000,
            "energy": 30,
            "excitement": 20,
            "emo_cog": 160,
            "anticipation": 40,
            "hesitation": 22,
            "uncertainty": 18,
            "stress": 40,
            "aggression": 35,
            "atmosphere": 4,
            "extreme_emotion": 20,
            "passionate": 25,
            "confidence": 20,
        },
    )

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            return RecognitionResult("こんにちは", segments)

    monkeypatch.setattr(
        cli_mod,
        "create_utterance_recognizer",
        lambda engine, config: FakeRecognizer(),
    )

    assert cli_mod.main([
        "--engine", "amivoice-async",
        "--output", "stdout",
        "--emoji-mode", "ojisan",
        "--emotion-suppress",
    ]) == 0
    assert capsys.readouterr().out == "こんにちは\n"


@pytest.mark.parametrize(
    ("extra_args", "expected"),
    [
        ([], "こんにちはだぞ！😤❗"),
        (["--no-ojisan-suffix"], "こんにちは😤❗"),
        (["--no-ojisan-suffix", "--emotion-amplify"], "こんにちは😤❗‼️"),
    ],
)
def test_ojisan_suffix_can_be_disabled_without_suppressing_emoji(
    monkeypatch, capsys, extra_args, expected
) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod, "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10), loud, *([silent] * 10)]),
    )
    segments = ({
        "starttime": 0, "endtime": 1000, "energy": 0, "excitement": 0,
        "anticipation": 0, "hesitation": 0, "uncertainty": 0, "stress": 0,
        "aggression": 35, "atmosphere": 0, "extreme_emotion": 20,
        "passionate": 0, "confidence": 0,
    },)
    results = iter([RecognitionResult("こんにちは", segments), RecognitionResult("そうしん。", segments)])

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            return next(results)

    monkeypatch.setattr(cli_mod, "create_utterance_recognizer", lambda engine, config: FakeRecognizer())
    assert cli_mod.main([
        "--engine", "amivoice-async", "--output", "stdout", "--confirm",
        "--emoji-mode", "ojisan", *extra_args,
    ]) == 0
    assert capsys.readouterr().out == f"{expected}\n"


@pytest.mark.parametrize("mode", ["none", "single"])
def test_no_ojisan_suffix_requires_ojisan(capsys, mode: str) -> None:
    from koe_fep.cli import main

    assert main(["--engine", "amivoice-async", "--emoji-mode", mode, "--no-ojisan-suffix"]) == 1
    assert "--no-ojisan-suffix は --emoji-mode ojisan と併用してください" in capsys.readouterr().err


@pytest.mark.parametrize(
    "mode_args, suffix",
    [
        ([], ""),
        (["--emoji-mode", "none"], ""),
        (["--lively-emoji"], "✨"),
        (["--emoji-mode", "single"], "✨"),
        (["--emoji-mode", "ojisan"], "💪✨🎶😅🤔💦"),
    ],
)
def test_async_cli_emoji_modes_exclude_commands(monkeypatch, capsys, mode_args, suffix: str) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult

    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod, "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10), loud, *([silent] * 10)]),
    )
    segments = (
        {"starttime": 0, "endtime": 1000, "energy": 30, "excitement": 20, "emo_cog": 160,
         "anticipation": 40, "hesitation": 22, "uncertainty": 18, "stress": 40},
        {"starttime": 1000, "endtime": 2000, "energy": 30, "excitement": 20, "emo_cog": 160,
         "anticipation": 40, "hesitation": 22, "uncertainty": 18, "stress": 40},
    )
    results = iter([RecognitionResult("こんにちは", segments), RecognitionResult("そうしん。", segments)])

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            return next(results)

    monkeypatch.setattr(cli_mod, "create_utterance_recognizer", lambda engine, config: FakeRecognizer())
    argv = ["--engine", "amivoice-async", "--output", "stdout", "--confirm", *mode_args]
    assert cli_mod.main(argv) == 0
    captured = capsys.readouterr()
    assert captured.out == f"こんにちは{suffix}\n"


def test_lively_emoji_requires_async_engine(capsys) -> None:
    from koe_fep.cli import main

    assert main(["--lively-emoji"]) == 1
    assert "--engine amivoice-async が必要" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["single", "ojisan"])
def test_emoji_modes_require_async_engine(capsys, mode: str) -> None:
    from koe_fep.cli import main

    assert main(["--emoji-mode", mode]) == 1
    assert "--engine amivoice-async が必要" in capsys.readouterr().err


@pytest.mark.parametrize(
    "mode, suffix", [("single", ""), ("ojisan", "😅🤔💦")]
)
def test_async_cli_ojisan_accepts_one_segment(monkeypatch, tmp_path, capsys, mode: str, suffix: str) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult

    config_path = tmp_path / "sentiment.json"
    config_path.write_text('{"hesitation": 16, "uncertainty": 14, "stress": 25}', encoding="utf-8")
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(audio_mod, "microphone_chunks", lambda sample_rate: iter([loud, *([silent] * 10)]))

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            return RecognitionResult("こんにちは", (
                {"starttime": 359, "endtime": 1357, "energy": 3, "excitement": 8, "emo_cog": 37,
                 "anticipation": 0, "hesitation": 17, "uncertainty": 16, "stress": 40},
            ))

    monkeypatch.setattr(cli_mod, "create_utterance_recognizer", lambda engine, config: FakeRecognizer())
    assert cli_mod.main([
        "--engine", "amivoice-async", "--output", "stdout",
        "--emoji-mode", mode, "--sentiment-config", str(config_path),
    ]) == 0
    assert capsys.readouterr().out == f"こんにちは{suffix}\n"


@pytest.mark.parametrize(
    "mode_args, suffix",
    [(["--lively-emoji"], "✨"), (["--emoji-mode", "ojisan"], "💪✨")],
)
def test_sentiment_config_changes_emoji_thresholds_in_cli(
    monkeypatch, tmp_path, capsys, mode_args, suffix: str
) -> None:
    import koe_fep.audio as audio_mod
    import koe_fep.cli as cli_mod
    from koe_fep.engine import RecognitionResult

    config_path = tmp_path / "sentiment.json"
    config_path.write_text('{"energy": 22}', encoding="utf-8")
    loud = (1000).to_bytes(2, "little", signed=True) * 160
    silent = b"\x00\x00" * 160
    monkeypatch.setenv("AMIVOICE_API_KEY", "test-key")
    monkeypatch.setattr(
        audio_mod, "microphone_chunks",
        lambda sample_rate: iter([loud, *([silent] * 10)]),
    )

    class FakeRecognizer:
        def recognize(self, audio: bytes) -> RecognitionResult:
            return RecognitionResult(
                "こんにちは",
                (
                    {"starttime": 0, "endtime": 1000, "energy": 22, "excitement": 18, "emo_cog": 140,
                     "anticipation": 0, "hesitation": 0, "uncertainty": 0, "stress": 0},
                    {"starttime": 1000, "endtime": 2000, "energy": 22, "excitement": 18, "emo_cog": 140,
                     "anticipation": 0, "hesitation": 0, "uncertainty": 0, "stress": 0},
                ),
            )

    monkeypatch.setattr(cli_mod, "create_utterance_recognizer", lambda engine, config: FakeRecognizer())
    assert cli_mod.main([
        "--engine", "amivoice-async", "--output", "stdout",
        *mode_args, "--sentiment-config", str(config_path),
    ]) == 0
    assert capsys.readouterr().out == f"こんにちは{suffix}\n"


def test_sentiment_config_supports_all_thresholds(tmp_path) -> None:
    from koe_fep.sentiment import LivelyThresholds, load_lively_thresholds

    config_path = tmp_path / "sentiment.json"
    config_path.write_text('{"energy": 22.5, "excitement": 16, "emo_cog": 120}', encoding="utf-8")
    assert load_lively_thresholds(str(config_path)) == LivelyThresholds(22.5, 16, 120)


def test_ojisan_emoji_uses_configured_thresholds(tmp_path) -> None:
    from koe_fep.sentiment import load_lively_thresholds, ojisan_emoji

    config_path = tmp_path / "sentiment.json"
    config_path.write_text('{"energy": 14, "anticipation": 10, "stress": 40}', encoding="utf-8")
    thresholds = load_lively_thresholds(str(config_path))
    segments = (
        {"starttime": 0, "endtime": 500, "energy": 14, "excitement": 10,
         "anticipation": 10, "hesitation": 10, "uncertainty": 10, "stress": 39},
        {"starttime": 500, "endtime": 1000, "energy": 14, "excitement": 10,
         "anticipation": 10, "hesitation": 10, "uncertainty": 10, "stress": 39},
    )
    assert ojisan_emoji(segments, thresholds) == "💪🎶"


@pytest.mark.parametrize(
    "content",
    ['{"energy": true}', '{"energy": -1}', '{"energy": NaN}', '{"energy": Infinity}',
     '{"enery": 20}', '[]', '{'],
)
def test_invalid_sentiment_config_is_reported_before_microphone(tmp_path, capsys, content: str) -> None:
    from koe_fep.cli import main

    config_path = tmp_path / "sentiment.json"
    config_path.write_text(content, encoding="utf-8")
    assert main([
        "--engine", "amivoice-async", "--lively-emoji", "--sentiment-config", str(config_path),
    ]) == 1
    assert "感情分析設定ファイル" in capsys.readouterr().err


def test_sentiment_config_requires_explicit_opt_in_and_existing_file(tmp_path, capsys) -> None:
    from koe_fep.cli import main

    missing = str(tmp_path / "missing.json")
    assert main(["--sentiment-config", missing]) == 1
    assert "--lively-emoji と併用" in capsys.readouterr().err
    assert main(["--engine", "amivoice-async", "--lively-emoji", "--sentiment-config", missing]) == 1
    assert "読み込めません" in capsys.readouterr().err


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
