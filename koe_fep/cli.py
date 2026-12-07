"""CLI エントリポイント: マイク → VAD → エンジン → 出力アダプタ。"""

from __future__ import annotations

import argparse
import os
import sys

from koe_fep import VERSION
from koe_fep.engine import EngineConfig, create_recognizer
from koe_fep.outputs import DEFAULT_CLEAR_WORDS, DEFAULT_ENTER_WORDS, build_commands, create_output


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="koe-fep",
        description="ハンズフリーの音声 FEP — 話すだけでフォーカス中のアプリにテキストを流し込む",
    )
    parser.add_argument("--engine", default="amivoice", help="認識エンジン（既定: amivoice）")
    parser.add_argument("--output", default="type", help="出力アダプタ: type | stdout（既定: type）")
    parser.add_argument("--vad-threshold", type=int, default=300, help="VAD の音量しきい値（RMS。既定: 300）")
    parser.add_argument(
        "--vad-preroll", type=int, default=3,
        help="発話検出前に遡って送るチャンク数（頭切れ対策。1チャンク=100ms。既定: 3）",
    )
    parser.add_argument("--no-vad", action="store_true", help="VAD ゲートを使わず常時送信する（無償枠に注意）")
    parser.add_argument(
        "--confirm", action="store_true",
        help="stdout を確定方式にする: 発話を溜めて「そうしん」で1行にまとめて出力、「もとい」で破棄",
    )
    parser.add_argument(
        "--words", default="",
        help="単語登録リスト。『表記 読み』を | で区切る（例: 'こえFEP こええふいーぴー|MyPedia まいぺでぃあ'）",
    )
    parser.add_argument("--profile-id", default="", help="AmiVoice のプロファイル ID（サーバ保存のユーザー辞書）")
    parser.add_argument(
        "--cmd-enter", default=DEFAULT_ENTER_WORDS,
        help=f"Enter を送る音声コマンド語（カンマ区切りで差し替え。既定: '{DEFAULT_ENTER_WORDS}'。"
             "例: 'エンター' や '改行'。独自の語は認識が揺れる場合 --words での単語登録も検討）",
    )
    parser.add_argument(
        "--cmd-clear", default=DEFAULT_CLEAR_WORDS,
        help=f"未送信分を全消去する音声コマンド語（カンマ区切りで差し替え。既定: '{DEFAULT_CLEAR_WORDS}'）",
    )
    parser.add_argument("--version", action="version", version=f"koe-fep {VERSION}")
    return parser


# 「もとい」は素の認識では「元井」「また」に化けるため、コマンド語彙に含まれる場合は常に登録する
MOTOI_WORD = "もとい もとい"


def build_profile_words(user_words: str, commands: dict[str, str] | None = None) -> str:
    """ユーザー指定の単語登録リストに、必要なコマンド語の登録を加える。"""
    needs_motoi = commands is None or "もとい" in commands
    parts = [p for p in (user_words, MOTOI_WORD if needs_motoi else "") if p]
    return "|".join(parts)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    commands = build_commands(args.cmd_enter, args.cmd_clear)
    extras = {}
    if args.profile_id:
        extras["profileId"] = args.profile_id
    profile_words = build_profile_words(args.words, commands)
    if profile_words:
        extras["profileWords"] = profile_words
    config = EngineConfig(api_key=os.environ.get("AMIVOICE_API_KEY", ""), extras=extras)
    try:
        recognizer = create_recognizer(args.engine, config)
        output = create_output(args.output, commands, confirm=args.confirm)
    except (ValueError, RuntimeError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    from koe_fep.audio import microphone_chunks
    from koe_fep.vad import gate

    chunks = microphone_chunks(config.sample_rate)
    if not args.no_vad:
        chunks = gate(chunks, threshold=args.vad_threshold, preroll_chunks=args.vad_preroll)

    print("koe-fep: 聞いています（Ctrl+C で終了）", file=sys.stderr)
    try:
        for text in recognizer.stream(chunks):
            output.emit(text)
    except KeyboardInterrupt:
        print("\nkoe-fep: 終了します", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
