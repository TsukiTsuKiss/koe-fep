"""AmiVoice 非同期 HTTP v2 による発話単位の認識と感情分析。"""

from __future__ import annotations

import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from typing import Any

from koe_fep.engine import EngineConfig, RecognitionResult, RecognitionTiming, UtteranceRejected

DEFAULT_ENDPOINT = "https://acp-api-async.amivoice.com/v2/recognitions"


def _wav_audio(audio: bytes, sample_rate: int) -> bytes:
    if not audio:
        raise ValueError("AmiVoice に送信する音声が空です")
    if len(audio) % 2:
        raise ValueError("16bit PCM 音声のサイズが不正です")

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(audio)
    return buffer.getvalue()


def _multipart_body(audio: bytes, domain: str) -> tuple[bytes, str]:
    boundary = f"koe-fep-{uuid.uuid4().hex}"
    parts = [
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="d"\r\n\r\n'
        f"{domain}\r\n",
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="a"; filename="utterance.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n",
    ]
    body = (
        parts[0].encode("utf-8")
        + parts[1].encode("utf-8")
        + audio
        + f"\r\n--{boundary}--\r\n".encode("ascii")
    )
    return body, f"multipart/form-data; boundary={boundary}"


def _domain_parameters(config: EngineConfig) -> str:
    extras = config.extras
    params = [
        f"grammarFileNames={extras.get('grammar', '-a-general')}",
        "sentimentAnalysis=True",
        "loggingOptOut=True",
    ]
    for name in ("profileId", "profileWords"):
        value = extras.get(name, "")
        if value:
            quoted = f'"{value}"' if " " in value else value
            params.append(f"{name}={quoted}")
    return " ".join(params)


def _recognized_text(payload: dict[str, Any]) -> str:
    text = payload.get("text")
    if isinstance(text, str) and text:
        return text

    results = payload.get("results")
    if isinstance(results, dict):
        text = results.get("text")
        if isinstance(text, str) and text:
            return text
        segments = results.get("segments")
    else:
        segments = payload.get("segments")

    if not isinstance(segments, list):
        return ""
    texts: list[str] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        segment_text = segment.get("text")
        if isinstance(segment_text, str):
            texts.append(segment_text)
            continue
        segment_results = segment.get("results")
        if isinstance(segment_results, list):
            texts.extend(
                item["text"]
                for item in segment_results
                if isinstance(item, dict) and isinstance(item.get("text"), str)
            )
    return "".join(texts)


def _sentiment_segments(payload: dict[str, Any]) -> tuple[dict[str, int | float], ...]:
    analysis = payload.get("sentiment_analysis")
    if not isinstance(analysis, dict):
        return ()
    segments = analysis.get("segments")
    if not isinstance(segments, list):
        return ()

    return tuple(
        {
            key: value
            for key, value in segment.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
        for segment in segments
        if isinstance(segment, dict)
    )


class AmiVoiceAsyncRecognizer:
    """発話音声を WAV で送信し、完了結果と ESAS セグメントを返す。"""

    def __init__(
        self,
        config: EngineConfig,
        *,
        poll_interval: float = 2.0,
        job_timeout: float = 300.0,
        request_timeout: float = 30.0,
    ) -> None:
        if not config.api_key:
            raise ValueError("AmiVoice の API キーが未設定です（環境変数 AMIVOICE_API_KEY）")
        self._config = config
        self._endpoint = config.extras.get("asyncEndpoint", DEFAULT_ENDPOINT)
        self._poll_interval = poll_interval
        self._job_timeout = job_timeout
        self._request_timeout = request_timeout

    def recognize(self, audio: bytes) -> RecognitionResult:
        wav_audio = _wav_audio(audio, self._config.sample_rate)
        body, content_type = _multipart_body(wav_audio, _domain_parameters(self._config))
        request = urllib.request.Request(
            self._endpoint,
            data=body,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self._config.api_key}",
                "Content-Type": content_type,
            },
            method="POST",
        )
        submission_start = time.perf_counter()
        job = self._request_json(request)
        polling_start = time.perf_counter()
        session_id = job.get("sessionid")
        if not isinstance(session_id, str) or not session_id:
            code = job.get("code", "")
            message = job.get("message", "ジョブ ID がありません")
            if code == "o":
                raise UtteranceRejected(f"AmiVoice が発話の認識を拒否しました (o): {message}")
            raise RuntimeError(f"AmiVoice ジョブ登録に失敗 ({code}): {message}")

        result_url = f"{self._endpoint.rstrip('/')}/{urllib.parse.quote(session_id, safe='')}"
        deadline = time.monotonic() + self._job_timeout
        polling_request_seconds = 0.0
        polling_sleep_seconds = 0.0
        polling_requests = 0
        while True:
            status_request = urllib.request.Request(
                result_url,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self._config.api_key}",
                },
            )
            request_start = time.perf_counter()
            result = self._request_json(status_request)
            polling_request_seconds += time.perf_counter() - request_start
            polling_requests += 1
            status = result.get("status")
            if status == "completed":
                return RecognitionResult(
                    text=_recognized_text(result),
                    sentiment_segments=_sentiment_segments(result),
                    timing=RecognitionTiming(
                        submission_seconds=polling_start - submission_start,
                        polling_seconds=time.perf_counter() - polling_start,
                        polling_request_seconds=polling_request_seconds,
                        polling_sleep_seconds=polling_sleep_seconds,
                        polling_requests=polling_requests,
                    ),
                )
            if status == "error":
                message = result.get("error_message", "原因不明")
                if isinstance(message, str) and re.search(
                    r"(?:^|[,\s])amineth_code='o'(?=,|$)", message
                ):
                    raise UtteranceRejected(f"AmiVoice が発話の認識を拒否しました (o): {message}")
                raise RuntimeError(f"AmiVoice 認識ジョブに失敗: {message}")
            if status not in {"queued", "started", "processing"}:
                raise RuntimeError(f"AmiVoice の不明なジョブ状態: {status!r}")

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"AmiVoice 認識ジョブが {self._job_timeout:g} 秒以内に完了しませんでした"
                )
            sleep_start = time.perf_counter()
            time.sleep(min(self._poll_interval, remaining))
            polling_sleep_seconds += time.perf_counter() - sleep_start

    def _request_json(self, request: urllib.request.Request) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(request, timeout=self._request_timeout) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"AmiVoice HTTP エラー ({exc.code}): {details}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"AmiVoice への接続に失敗: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("AmiVoice から不正な JSON が返されました") from exc

        if not isinstance(payload, dict):
            raise RuntimeError("AmiVoice から想定外の JSON 形式が返されました")
        return payload
