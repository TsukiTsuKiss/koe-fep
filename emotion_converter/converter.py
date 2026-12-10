"""テキストと手動モードから、表示・読み上げ用の表現を作る試作。"""

from __future__ import annotations

import argparse
import io
import json
import os
import select
import subprocess
import sys
import termios
import threading
import tty
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Literal

Mode = Literal["neutral", "amplify", "suppress"]

VOICES: dict[str, tuple[int, str]] = {
    "11": (3, "ずんだもん／ノーマル"),
    "12": (1, "ずんだもん／あまあま"),
    "13": (7, "ずんだもん／ツンツン"),
    "14": (5, "ずんだもん／セクシー"),
    "15": (22, "ずんだもん／ささやき"),
    "16": (38, "ずんだもん／ヒソヒソ"),
    "21": (2, "四国めたん／ノーマル"),
    "22": (0, "四国めたん／あまあま"),
    "23": (6, "四国めたん／ツンツン"),
    "24": (4, "四国めたん／セクシー"),
    "25": (36, "四国めたん／ささやき"),
    "26": (37, "四国めたん／ヒソヒソ"),
    "31": (8, "春日部つむぎ／ノーマル"),
}

EMOJI_STYLES: tuple[tuple[str, str], ...] = (
    ("😅", "2"),
    ("😤❗", "3"),
    ("😤", "3"),
    ("🤔💦", "4"),
    ("🤫", "5"),
)


def emoji_voice(text: str, speaker: int) -> tuple[int, str | None]:
    """絵文字に対応するスタイルを、選択中のキャラクターに適用する。"""
    match = next(((emoji, style) for emoji, style in EMOJI_STYLES if emoji in text), None)
    if match is None:
        return speaker, None
    emoji, style = match
    character = next((code[0] for code, (voice_id, _) in VOICES.items() if voice_id == speaker), None)
    target = VOICES.get(character + style) if character is not None else None
    if target is None:
        return speaker, f"絵文字 {emoji}: 対応するスタイルがありません（ID {speaker} を維持）"
    target_id, name = target
    return target_id, f"絵文字 {emoji}: {name}（この発話のみ）"


class VoiceSelector:
    """端末の2桁キー操作で次の発話に使うスタイルを選ぶ。"""

    def __init__(self, fd: int, speaker: int) -> None:
        self._fd = fd
        self._speaker = speaker
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._read_keys)
        self._original_settings: list | None = None

    def __enter__(self) -> VoiceSelector:
        self._original_settings = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd, termios.TCSANOW)
        try:
            self._thread.start()
        except RuntimeError:
            termios.tcsetattr(self._fd, termios.TCSANOW, self._original_settings)
            raise
        return self

    def __exit__(self, *args: object) -> None:
        self._stop.set()
        try:
            self._thread.join()
        finally:
            if self._original_settings is not None:
                termios.tcsetattr(self._fd, termios.TCSANOW, self._original_settings)

    def speaker(self) -> int:
        with self._lock:
            return self._speaker

    def _read_keys(self) -> None:
        first = ""
        try:
            while not self._stop.is_set():
                ready, _, _ = select.select([self._fd], [], [], 0.1)
                if not ready:
                    continue
                key = os.read(self._fd, 1)
                if not key:
                    print("koe-fep: キー入力端末が閉じられました", file=sys.stderr, flush=True)
                    return
                if key == b"\x1b":
                    first = ""
                    print("声の選択を取り消しました", file=sys.stderr, flush=True)
                elif key in b"123456789":
                    digit = key.decode("ascii")
                    if not first:
                        first = digit
                        print(f"声の選択: {first}…", file=sys.stderr, flush=True)
                    else:
                        code, first = first + digit, ""
                        if code not in VOICES:
                            print(f"未対応の組み合わせ: {code}（変更なし）", file=sys.stderr, flush=True)
                            continue
                        speaker, name = VOICES[code]
                        with self._lock:
                            self._speaker = speaker
                        print(f"次の発話: {name}（{code}）", file=sys.stderr, flush=True)
                else:
                    first = ""
                    print("1〜9を2桁入力してください（変更なし）", file=sys.stderr, flush=True)
        except OSError as exc:
            print(f"キー入力エラー: {exc}（声の切り替え停止）", file=sys.stderr, flush=True)


def display_text(text: str, mode: Mode) -> str:
    """入力本文を保持し、増幅時のみ表示用の記号を添える。"""
    return text + "❗" if mode == "amplify" else text


def synthesize(text: str, mode: Mode, speaker: int, endpoint: str) -> bytes:
    """VOICEVOX ENGINE で入力本文を音声に変換する。"""
    base = endpoint.rstrip("/")
    query_args = urllib.parse.urlencode({"text": text, "speaker": speaker})
    request = urllib.request.Request(f"{base}/audio_query?{query_args}", data=b"", method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            query = json.load(response)
        if not isinstance(query, dict):
            raise ValueError("VOICEVOX の audio_query が JSON オブジェクトではありません")

        if mode == "amplify":
            query["speedScale"] = 1.1
            query["intonationScale"] = 1.3
        elif mode == "suppress":
            query["speedScale"] = 0.95
            query["intonationScale"] = 0.6

        data = json.dumps(query, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{base}/synthesis?{urllib.parse.urlencode({'speaker': speaker})}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            audio = response.read()
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav:
                if wav.getnframes() == 0:
                    raise ValueError("VOICEVOX から空の音声が返されました")
        except (wave.Error, EOFError) as exc:
            raise ValueError("VOICEVOX から不正な WAV が返されました") from exc
        return audio
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"VOICEVOX HTTP エラー ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"VOICEVOX への通信に失敗しました: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError("VOICEVOX の audio_query が不正な JSON です") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="テキストの表現と VOICEVOX の話し方を試す")
    parser.add_argument("text", nargs="?", help="読み上げるテキスト")
    parser.add_argument("--mode", choices=("neutral", "amplify", "suppress"), default="neutral")
    parser.add_argument("--speaker", type=int, default=1, help="VOICEVOX のスタイル ID（既定: 1）")
    parser.add_argument("--url", default="http://127.0.0.1:50021", help="VOICEVOX ENGINE の URL")
    parser.add_argument("--output", type=Path, required=True, help="出力 WAV ファイル")
    parser.add_argument("--overwrite", action="store_true", help="既存の出力ファイルを上書きする")
    parser.add_argument("--play", action="store_true", help="合成後に aplay で再生する")
    parser.add_argument(
        "--emoji-voice", action="store_true",
        help="本文中の絵文字で、その発話だけ話し方を選ぶ（試験的）",
    )
    parser.add_argument(
        "--interactive", action="store_true",
        help="標準入力を1行ずつ読み上げ、端末の2桁キーで声を切り替える",
    )
    args = parser.parse_args(argv)
    if args.interactive:
        if args.text is not None:
            parser.error("--interactive ではテキストを標準入力から渡してください")
        if sys.stdin.isatty():
            parser.error("--interactive にはパイプなどでテキストを渡してください")
        if not args.overwrite:
            parser.error("--interactive では --overwrite を指定してください")
    elif args.text is None or not args.text.strip():
        parser.error("テキストは空にできません")
    if args.speaker < 0:
        parser.error("--speaker は 0 以上にしてください")
    parsed = urllib.parse.urlsplit(args.url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        parser.error("--url は http または https の URL にしてください")

    try:
        def emit(text: str, speaker: int) -> None:
            if not args.overwrite and args.output.exists():
                raise FileExistsError(f"{args.output} は既に存在します。上書きするには --overwrite を指定してください")
            if args.emoji_voice:
                speaker, message = emoji_voice(text, speaker)
                if message is not None:
                    print(message, file=sys.stderr, flush=True)
            audio = synthesize(text, args.mode, speaker, args.url)
            with args.output.open("wb" if args.overwrite else "xb") as file:
                file.write(audio)
            print(f"表示: {display_text(text, args.mode)}", flush=True)
            print(f"読み上げ: {text}", flush=True)
            print(f"音声ファイル: {args.output}", flush=True)
            if args.play:
                subprocess.run(["aplay", "--", str(args.output)], check=True, stdin=subprocess.DEVNULL)

        if args.interactive:
            with open("/dev/tty", "rb", buffering=0) as terminal:
                with VoiceSelector(terminal.fileno(), args.speaker) as selector:
                    print(
                        f"声の切り替え: 端末で2桁入力（現在のスタイルID: {args.speaker}、終了: Ctrl+C）",
                        file=sys.stderr, flush=True,
                    )
                    for line in sys.stdin:
                        text = line.rstrip("\r\n")
                        if text.strip():
                            emit(text, selector.speaker())
        else:
            emit(args.text, args.speaker)
    except KeyboardInterrupt:
        print("\n終了します", file=sys.stderr)
        return 130
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
