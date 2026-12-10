"""感情分析値から不確かな声の傾向を示す試験的な絵文字を選ぶ。"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LivelyThresholds:
    energy: float = 25
    excitement: float = 18
    emo_cog: float = 140


def load_lively_thresholds(path: str) -> LivelyThresholds:
    """JSON ファイルから閾値を読み、未指定の項目には既定値を使う。"""
    try:
        with Path(path).open(encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"感情分析設定ファイル {path} を読み込めません: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"感情分析設定ファイル {path} は JSON オブジェクトにしてください")

    defaults = LivelyThresholds()
    values = {
        "energy": defaults.energy,
        "excitement": defaults.excitement,
        "emo_cog": defaults.emo_cog,
    }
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


def lively_emoji(
    segments: tuple[dict[str, int | float], ...],
    thresholds: LivelyThresholds = LivelyThresholds(),
) -> str:
    """複数セグメントの時間加重平均が仮の閾値を満たす場合だけ返す。"""
    if len(segments) < 2:
        return ""

    limits = {
        "energy": thresholds.energy,
        "excitement": thresholds.excitement,
        "emo_cog": thresholds.emo_cog,
    }
    weighted = dict.fromkeys(limits, 0.0)
    total_duration = 0.0
    for segment in segments:
        start = segment.get("starttime")
        end = segment.get("endtime")
        if start is None or end is None or not math.isfinite(start) or not math.isfinite(end):
            return ""
        duration = end - start
        if duration <= 0 or not math.isfinite(duration):
            return ""
        for key in limits:
            value = segment.get(key)
            if value is None or not math.isfinite(value):
                return ""
            weighted[key] += value * duration
        total_duration += duration

    if not math.isfinite(total_duration):
        return ""
    if all(weighted[key] / total_duration >= threshold for key, threshold in limits.items()):
        return "✨"
    return ""
