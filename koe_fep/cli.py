"""CLI エントリポイント: マイク → VAD → エンジン → 出力アダプタ。"""

from __future__ import annotations

import argparse
import os
import sys

from koe_fep import VERSION
from koe_fep.engine import (
    EngineConfig,
    UtteranceRejected,
    create_recognizer,
    create_utterance_recognizer,
)
from koe_fep.outputs import (
    DEFAULT_CLEAR_WORDS,
    DEFAULT_ENTER_WORDS,
    build_command_bindings,
    build_commands,
    create_output,
)
from koe_fep.sentiment import (
    LivelyThresholds,
    lively_emoji,
    load_lively_thresholds,
    ojisan_emoji,
    ojisan_suffix,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="koe-fep",
        description="ハンズフリーの音声 FEP — 話すだけでフォーカス中のアプリにテキストを流し込む",
    )
    parser.add_argument(
        "--engine", default="amivoice",
        help="認識エンジン: amivoice | amivoice-async（発話単位の感情分析）",
    )
    parser.add_argument("--output", default="type", help="出力アダプタ: type | stdout（既定: type）")
    parser.add_argument("--vad-threshold", type=int, default=300, help="VAD の音量しきい値（RMS。既定: 300）")
    parser.add_argument(
        "--vad-preroll", type=int, default=3,
        help="発話検出前に遡って送るチャンク数（頭切れ対策。1チャンク=100ms。既定: 3）",
    )
    parser.add_argument("--no-vad", action="store_true", help="VAD ゲートを使わず常時送信する（無償枠に注意）")
    emoji_options = parser.add_mutually_exclusive_group()
    emoji_options.add_argument(
        "--lively-emoji", action="store_true",
        help="感情分析が仮の基準を満たす場合に ✨ を添える（amivoice-async 専用・試験的）",
    )
    emoji_options.add_argument(
        "--emoji-mode", choices=("none", "single", "ojisan"), default=None,
        help="文末の絵文字: none | single | ojisan（既定: none、single/ojisan は amivoice-async 専用）",
    )
    parser.add_argument(
        "--no-ojisan-suffix", action="store_true",
        help="ojisan モードで語尾を追加せず、絵文字のみ付ける",
    )
    parser.add_argument(
        "--sentiment-config",
        help="絵文字の判定閾値を指定する JSON ファイル（single/ojisan モードで使用）",
    )
    parser.add_argument(
        "--timing", action="store_true",
        help="発話ごとの認識待ち時間を stderr に表示する（amivoice-async 専用）",
    )
    emotion_options = parser.add_mutually_exclusive_group()
    emotion_options.add_argument(
        "--emotion-amplify", action="store_true",
        help="ojisan モードの語尾とビックリマークを感情強度に応じて強める（試験的）",
    )
    emotion_options.add_argument(
        "--emotion-suppress", action="store_true",
        help="ojisan モードで感情表現の語尾と絵文字を付けず本文だけ出力する（試験的）",
    )
    parser.add_argument(
        "--confirm", action="store_true",
        help="stdout を確定方式にする: 発話を溜めて「そうしん」で出力",
    )
    parser.add_argument(
        "--words", default="",
        help="単語登録リスト。『表記 読み』を | で区切る（例: 'こえFEP こええふいーぴー|MyPedia まいぺでぃあ'）",
    )
    parser.add_argument("--profile-id", default="", help="AmiVoice のプロファイル ID（サーバ保存のユーザー辞書）")
    parser.add_argument(
        "--cmd-enter",
        help=f"Enter を送る音声コマンド語（カンマ区切りで差し替え。既定: '{DEFAULT_ENTER_WORDS}'。"
             "例: 'エンター' や '改行'。独自の語は認識が揺れる場合 --words での単語登録も検討）",
    )
    parser.add_argument(
        "--cmd-clear",
        help=f"未送信分を全消去する音声コマンド語（カンマ区切りで差し替え。既定: '{DEFAULT_CLEAR_WORDS}'）",
    )
    parser.add_argument("--command-config", help="type または stdout --confirm の音声コマンド設定 JSON")
    parser.add_argument("--version", action="version", version=f"koe-fep {VERSION}")
    return parser


# 「もとい」は素の認識では「元井」「また」に化けるため、コマンド語彙に含まれる場合は常に登録する
MOTOI_WORD = "もとい もとい"


def build_profile_words(user_words: str, commands: dict[str, str] | None = None) -> str:
    """ユーザー指定の単語登録リストに、必要なコマンド語の登録を加える。"""
    needs_motoi = commands is None or "もとい" in commands
    parts = [p for p in (user_words, MOTOI_WORD if needs_motoi else "") if p]
    return "|".join(parts)


def report_sentiment(segments: tuple[dict[str, int | float], ...]) -> None:
    """感情分析セグメントの時間範囲と数値を stderr に表示する。"""
    print(f"koe-fep: 感情分析 {len(segments)} セグメント", file=sys.stderr)
    for index, segment in enumerate(segments, start=1):
        start = segment.get("starttime")
        end = segment.get("endtime")
        time_range = (
            f" {start:g}-{end:g}ms"
            if isinstance(start, (int, float)) and isinstance(end, (int, float))
            else ""
        )
        values = ", ".join(
            f"{name}={value:g}"
            for name, value in sorted(segment.items())
            if name not in {"starttime", "endtime"}
        )
        print(f"  ESAS[{index}]{time_range}: {values}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command_config is not None and not (
            args.output == "type" or (args.output == "stdout" and args.confirm)
        ):
            raise ValueError("--command-config は --output type または --output stdout --confirm で使用してください")
        mode_commands = None
        if args.output == "type" or (args.output == "stdout" and args.confirm):
            commands, mode_commands = build_command_bindings(
                args.cmd_enter, args.cmd_clear, args.command_config, type_output=args.output == "type",
            )
        else:
            commands = build_commands(
                args.cmd_enter if args.cmd_enter is not None else DEFAULT_ENTER_WORDS,
                args.cmd_clear if args.cmd_clear is not None else f"もとい,{DEFAULT_CLEAR_WORDS}",
            )
        extras = {}
        if args.profile_id:
            extras["profileId"] = args.profile_id
        profile_words = build_profile_words(args.words, commands)
        if profile_words:
            extras["profileWords"] = profile_words
        config = EngineConfig(api_key=os.environ.get("AMIVOICE_API_KEY", ""), extras=extras)
        async_mode = args.engine == "amivoice-async"
        emoji_mode = "single" if args.lively_emoji else (args.emoji_mode or "none")
        if async_mode and args.no_vad:
            raise ValueError("amivoice-async は発話区切りに VAD を使うため --no-vad と併用できません")
        if emoji_mode != "none" and not async_mode:
            raise ValueError("絵文字モードは --engine amivoice-async が必要です")
        if args.timing and not async_mode:
            raise ValueError("--timing は --engine amivoice-async が必要です")
        if args.emotion_amplify and emoji_mode != "ojisan":
            raise ValueError("--emotion-amplify は --emoji-mode ojisan と併用してください")
        if args.emotion_suppress and emoji_mode != "ojisan":
            raise ValueError("--emotion-suppress は --emoji-mode ojisan と併用してください")
        if args.no_ojisan_suffix and emoji_mode != "ojisan":
            raise ValueError("--no-ojisan-suffix は --emoji-mode ojisan と併用してください")
        if args.sentiment_config is not None and emoji_mode == "none":
            raise ValueError("--sentiment-config は --lively-emoji と併用、または single/ojisan を指定してください")
        thresholds = (
            load_lively_thresholds(args.sentiment_config)
            if args.sentiment_config is not None
            else LivelyThresholds()
        )
        recognizer = (
            create_utterance_recognizer(args.engine, config)
            if async_mode
            else create_recognizer(args.engine, config)
        )
        output = create_output(args.output, commands, confirm=args.confirm, mode_commands=mode_commands)
    except (ValueError, RuntimeError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    from koe_fep.audio import microphone_chunks
    from koe_fep.vad import gate

    chunks = microphone_chunks(config.sample_rate)
    print("koe-fep: 聞いています（Ctrl+C で終了）", file=sys.stderr)
    try:
        if async_mode:
            from koe_fep.vad import utterances

            for audio in utterances(
                chunks,
                threshold=args.vad_threshold,
                preroll_chunks=args.vad_preroll,
            ):
                try:
                    result = recognizer.recognize(audio)
                except UtteranceRejected as exc:
                    print(f"koe-fep: {exc}（この発話をスキップします）", file=sys.stderr)
                    continue
                if result.text:
                    text = result.text
                    if emoji_mode != "none" and not output.is_command(text):
                        if emoji_mode == "single":
                            text += lively_emoji(result.sentiment_segments, thresholds)
                        elif args.emotion_suppress:
                            pass
                        else:
                            if not args.no_ojisan_suffix:
                                text += ojisan_suffix(
                                    result.sentiment_segments,
                                    thresholds,
                                    amplify=args.emotion_amplify,
                                )
                            text += ojisan_emoji(
                                result.sentiment_segments,
                                thresholds,
                                amplify=args.emotion_amplify,
                            )
                    output.emit(text)
                report_sentiment(result.sentiment_segments)
                if args.timing and result.timing is None:
                    print("koe-fep: 認識時間の計測データがありません", file=sys.stderr)
                elif args.timing and result.timing is not None:
                    timing = result.timing
                    print(
                        f"koe-fep: 時間 ジョブ登録={timing.submission_seconds:.2f}秒 "
                        f"完了待ち={timing.polling_seconds:.2f}秒 "
                        f"（確認{timing.polling_requests}回・通信={timing.polling_request_seconds:.2f}秒・"
                        f"待機={timing.polling_sleep_seconds:.2f}秒）",
                        file=sys.stderr,
                    )
        else:
            if not args.no_vad:
                chunks = gate(chunks, threshold=args.vad_threshold, preroll_chunks=args.vad_preroll)
            for text in recognizer.stream(chunks):
                output.emit(text)
    except KeyboardInterrupt:
        print("\nkoe-fep: 終了します", file=sys.stderr)
    except (RuntimeError, TimeoutError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
