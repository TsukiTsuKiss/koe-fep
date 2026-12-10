"""感情分析値から不確かな声の傾向を示す試験的な絵文字を選ぶ。"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class LivelyThresholds:
    energy: float = 25
    excitement: float = 18
    emo_cog: float = 140
    anticipation: float = 30
    hesitation: float = 20
    uncertainty: float = 15
    stress: float = 30
    aggression: float = 30
    atmosphere: float = 3
    extreme_emotion: float = 15
    passionate: float = 20
    confidence: float = 20


def load_lively_thresholds(path: str) -> LivelyThresholds:
    """JSON ファイルから閾値を読み、未指定の項目には既定値を使う。"""
    try:
        with Path(path).open(encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"感情分析設定ファイル {path} を読み込めません: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"感情分析設定ファイル {path} は JSON オブジェクトにしてください")

    values = asdict(LivelyThresholds())
    for key, value in data.items():
        if key not in values:
            raise ValueError(f"感情分析設定ファイル {path}: 未対応の項目 {key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"感情分析設定ファイル {path}: {key} は0以上の有限な数値にしてください")
        try:
            number = float(value)
        except OverflowError as exc:
            raise ValueError(f"感情分析設定ファイル {path}: {key} が大きすぎます") from exc
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"感情分析設定ファイル {path}: {key} は0以上の有限な数値にしてください")
        values[key] = number
    return LivelyThresholds(**values)


def _weighted_averages(
    segments: tuple[dict[str, int | float], ...],
    keys: tuple[str, ...],
    *,
    min_segments: int = 2,
) -> dict[str, float] | None:
    if len(segments) < min_segments:
        return None

    weighted = dict.fromkeys(keys, 0.0)
    total_duration = 0.0
    for segment in segments:
        start = segment.get("starttime")
        end = segment.get("endtime")
        if start is None or end is None or not math.isfinite(start) or not math.isfinite(end):
            return None
        duration = end - start
        if duration <= 0 or not math.isfinite(duration):
            return None
        for key in keys:
            value = segment.get(key)
            if value is None or not math.isfinite(value):
                return None
            weighted[key] += value * duration
        total_duration += duration

    if not math.isfinite(total_duration) or not all(math.isfinite(value) for value in weighted.values()):
        return None
    return {key: value / total_duration for key, value in weighted.items()}


def lively_emoji(
    segments: tuple[dict[str, int | float], ...],
    thresholds: LivelyThresholds = LivelyThresholds(),
) -> str:
    """複数セグメントの時間加重平均が仮の閾値を満たす場合だけ返す。"""
    limits = {
        "energy": thresholds.energy,
        "excitement": thresholds.excitement,
        "emo_cog": thresholds.emo_cog,
    }
    averages = _weighted_averages(segments, tuple(limits))
    if averages is None:
        return ""
    if all(averages[key] >= threshold for key, threshold in limits.items()):
        return "✨"
    return ""


def ojisan_emoji(
    segments: tuple[dict[str, int | float], ...],
    thresholds: LivelyThresholds = LivelyThresholds(),
    *,
    amplify: bool = False,
) -> str:
    """各指標の時間加重平均を独立に仮の絵文字へ対応させる。"""
    base_rules = (
        ("energy", thresholds.energy, "💪"),
        ("excitement", thresholds.excitement, "✨"),
        ("anticipation", thresholds.anticipation, "🎶"),
        ("hesitation", thresholds.hesitation, "😅"),
        ("uncertainty", thresholds.uncertainty, "🤔"),
        ("stress", thresholds.stress, "💦"),
    )
    averages = _weighted_averages(segments, tuple(key for key, _, _ in base_rules), min_segments=1)
    if averages is None:
        return ""
    result = "".join(emoji for key, threshold, emoji in base_rules if averages[key] >= threshold)

    optional_rules = (
        ("aggression", thresholds.aggression, "😤"),
        ("atmosphere", thresholds.atmosphere, "🌤"),
        ("extreme_emotion", thresholds.extreme_emotion, "❗"),
        ("passionate", thresholds.passionate, "🔥"),
        ("confidence", thresholds.confidence, "👍"),
    )
    optional_keys = tuple(key for key, _, _ in optional_rules)
    optional_averages = _weighted_averages(segments, optional_keys, min_segments=1)
    if optional_averages is not None:
        result += "".join(
            emoji for key, threshold, emoji in optional_rules
            if optional_averages[key] >= threshold
        )
    if amplify:
        intensity = ojisan_intensity(segments, thresholds)
        marker = "‼️" if intensity == "high" else ("❗" if intensity == "medium" else "")
        if marker and marker not in result:
            result += marker
    return result


def ojisan_intensity(
    segments: tuple[dict[str, int | float], ...],
    thresholds: LivelyThresholds = LivelyThresholds(),
) -> str:
    """感情増幅時に使う大きさを、仮のルールで high/medium/low に分類する。"""
    keys = (
        "aggression",
        "atmosphere",
        "extreme_emotion",
        "passionate",
        "confidence",
        "energy",
        "excitement",
        "stress",
    )
    averages = _weighted_averages(segments, keys, min_segments=1)
    if averages is None:
        return "low"
    if (
        averages["aggression"] >= thresholds.aggression
        or averages["extreme_emotion"] >= thresholds.extreme_emotion
        or averages["passionate"] >= thresholds.passionate
        or (
            averages["energy"] >= thresholds.energy
            and averages["excitement"] >= thresholds.excitement
        )
    ):
        return "high"
    if (
        averages["stress"] >= thresholds.stress
        or averages["energy"] >= thresholds.energy
        or averages["excitement"] >= thresholds.excitement
        or averages["atmosphere"] >= thresholds.atmosphere
    ):
        return "medium"
    return "low"


def ojisan_suffix(
    segments: tuple[dict[str, int | float], ...],
    thresholds: LivelyThresholds = LivelyThresholds(),
    *,
    amplify: bool = False,
) -> str:
    """声の傾向に応じて、短いおじさん構文風の語尾を選ぶ。"""
    style_keys = (
        "aggression",
        "atmosphere",
        "extreme_emotion",
        "passionate",
        "confidence",
        "energy",
        "excitement",
        "anticipation",
        "hesitation",
        "uncertainty",
        "stress",
    )
    averages = _weighted_averages(segments, style_keys, min_segments=1)
    if averages is None:
        return ""

    if averages["aggression"] >= thresholds.aggression or averages["extreme_emotion"] >= thresholds.extreme_emotion:
        return "だぞ！！" if amplify else "だぞ！"
    if averages["passionate"] >= thresholds.passionate:
        return "だぜ！！" if amplify else "だぜ！"
    if averages["confidence"] >= thresholds.confidence or (
        averages["energy"] >= thresholds.energy and averages["excitement"] >= thresholds.excitement
    ):
        return "だぜ！！" if amplify else "だぜ！"
    if averages["stress"] >= thresholds.stress:
        return "だね…！" if amplify else "だね…"
    if averages["uncertainty"] >= thresholds.uncertainty:
        return "かな？！" if amplify else "かな？"
    if averages["hesitation"] >= thresholds.hesitation:
        return "ね…！" if amplify else "ね…"
    if averages["anticipation"] >= thresholds.anticipation or averages["atmosphere"] >= thresholds.atmosphere:
        return "だね～～" if amplify else "だね～"
    return ""
