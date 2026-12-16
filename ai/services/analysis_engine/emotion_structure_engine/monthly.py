from __future__ import annotations
from typing import List, Dict, Any, Optional
import math
from ..models import WeeklySnapshot, MonthlyReport, Narrative, LABELS
from .weekly import aggregate_time_bucket_rows


def _attach_monthly_time_bucket_aliases(report: MonthlyReport, time_buckets: List[Dict[str, Any]]) -> MonthlyReport:
    """Keep monthly serialization compatible even if models.py is not updated yet.

    - Always expose both `time_buckets` and `timeBuckets` in `to_dict()`
    - Attach the attribute on the instance when possible
    """
    try:
        setattr(report, "time_buckets", time_buckets)
    except Exception:
        pass

    def _to_dict_with_aliases() -> Dict[str, Any]:
        base = {}
        try:
            from dataclasses import asdict
            base = asdict(report)
        except Exception:
            try:
                base = dict(vars(report))
            except Exception:
                base = {}

        weeks = []
        for w in getattr(report, "weeks", []) or []:
            try:
                weeks.append(w.to_dict())
            except Exception:
                try:
                    weeks.append(dict(vars(w)))
                except Exception:
                    weeks.append({})
        base["weeks"] = weeks
        base["time_buckets"] = time_buckets
        base["timeBuckets"] = time_buckets
        return base

    try:
        setattr(report, "to_dict", _to_dict_with_aliases)
    except Exception:
        pass
    return report



def _make_monthly_report(*, time_buckets: List[Dict[str, Any]], **kwargs: Any) -> MonthlyReport:
    """Construct MonthlyReport with backward compatibility for older models.py."""
    try:
        report = MonthlyReport(time_buckets=time_buckets, **kwargs)
    except TypeError:
        report = MonthlyReport(**kwargs)
    return _attach_monthly_time_bucket_aliases(report, time_buckets)



def _extract_week_time_buckets(week: WeeklySnapshot) -> List[Dict[str, Any]]:
    """Accept both snake_case and camelCase time bucket payloads from weekly snapshots."""
    try:
        rows = getattr(week, "time_buckets", None)
        if isinstance(rows, list):
            return rows
    except Exception:
        pass
    try:
        rows = getattr(week, "timeBuckets", None)
        if isinstance(rows, list):
            return rows
    except Exception:
        pass
    try:
        payload = week.to_dict()
        if isinstance(payload, dict):
            rows = payload.get("time_buckets")
            if isinstance(rows, list):
                return rows
            rows = payload.get("timeBuckets")
            if isinstance(rows, list):
                return rows
    except Exception:
        pass
    return []



def _cosine_distance(vec_a: Dict[str, float], vec_b: Dict[str, float]) -> float:
    dot = sum(vec_a.get(l, 0.0) * vec_b.get(l, 0.0) for l in LABELS)
    na = math.sqrt(sum(vec_a.get(l, 0.0) ** 2 for l in LABELS))
    nb = math.sqrt(sum(vec_b.get(l, 0.0) ** 2 for l in LABELS))
    if na == 0 or nb == 0:
        return 0.0
    cos = dot / (na * nb)
    cos = max(min(cos, 1.0), -1.0)
    return 1.0 - cos



def assemble_monthly(weeks: List[WeeklySnapshot], period: str) -> MonthlyReport:
    # expects 4 weeks ordered
    share_trend = [w.share for w in weeks]
    alternation_trend = [w.alternation_rate for w in weeks]
    intensity_std_trend = [w.intensity.get("std") if w.intensity else None for w in weeks]

    name_set = set()
    for w in weeks:
        name_set |= set(w.motif_counts.keys())
    motif_trend = []
    for name in sorted(name_set):
        motif_trend.append({"name": name, "wk_counts": [w.motif_counts.get(name, 0) for w in weeks]})

    distances = []
    for i in range(max(0, len(weeks) - 1)):
        distances.append(_cosine_distance(weeks[i].share, weeks[i + 1].share))
    center_shift = {"distances": distances, "metric": "cosine"}

    # Standard monthly time buckets = aggregate all weekly time buckets into one monthly view.
    time_buckets = aggregate_time_bucket_rows([_extract_week_time_buckets(w) for w in weeks])

    return _make_monthly_report(
        period=period,
        weeks=weeks,
        share_trend=share_trend,
        alternation_trend=alternation_trend,
        intensity_std_trend=intensity_std_trend,
        motif_trend=motif_trend,
        center_shift=center_shift,
        summary={},
        time_buckets=time_buckets,
    )



def _label_ja(l: str) -> str:
    return {"joy": "喜び", "sadness": "悲しみ", "anxiety": "不安", "anger": "怒り", "peace": "平穏"}.get(l, l)



def _leaders(week: WeeklySnapshot) -> List[str]:
    # Weekly shares already include intensity. Zeroes are never observations.
    if week.n_events <= 0:
        return []
    peak = max(week.share.values(), default=0.0)
    return [key for key in LABELS if peak > 0 and week.share.get(key) == peak]


def narrate_monthly(report: MonthlyReport) -> Narrative:
    weeks = report.weeks
    period = report.period
    leaders = [_leaders(w) for w in weeks]
    unique = [labels[0] if len(labels) == 1 else None for labels in leaders]
    pivot = next((i for i in range(1, len(weeks))
                  if unique[i - 1] and unique[i] and unique[i - 1] != unique[i]), None)

    parts = []
    if unique and all(unique):
        # Preserve the existing continuous, unambiguous series.
        first_top, last_top = unique[0], unique[-1]
        parts.append(f"今月は{_label_ja(first_top)}と{_label_ja(last_top)}が中心に現れ、全体を通して緩やかなリズムが続いた。")
    else:
        # Never infer a transition across a gap or from an arbitrary tie winner.
        for index, labels in enumerate(leaders, 1):
            if not labels:
                continue
            names = ("と" if len(labels) == 2 else "、").join(f"「{_label_ja(key)}」" for key in labels)
            if len(labels) == 1:
                parts.append(f"第{index}週は{names}が中心に現れた。")
            else:
                parts.append(f"第{index}週は{names}が同じ割合で最も高かった。")
    if pivot is not None:
        parts.append(
            f"第{pivot + 1}週を境に、重心が{_label_ja(unique[pivot - 1])}から{_label_ja(unique[pivot])}方向へと移行した兆しがある。"
        )

    total_by_name: Dict[str, int] = {}
    for mt in report.motif_trend:
        total_by_name[mt["name"]] = sum(mt["wk_counts"])
    if total_by_name:
        name = max(total_by_name.items(), key=lambda kv: kv[1])[0]
        total = total_by_name[name]
        readable = name.replace("-", "→")
        if readable == "sadness→peace→joy":
            term = "補正ループ（悲しみ→平穏→喜び）"
        elif readable == "anxiety→peace→joy":
            term = "補正ループ（不安→平穏→喜び）"
        else:
            term = f"モチーフ（{readable}）"
        parts.append(f"{term}が月内で{total}回観測され、整え直す動きが印象的だった。")

    structural_comment = " ".join(parts) if parts else "今月の観測は簡潔だった。"
    gentle_comment = "今月も観測を続けられたこと自体が大切です。無理のないリズムで大丈夫です。"
    next_points = ["来月は、今月の落ち着きがどの週で再現されるかを軽く観測してみましょう。"]
    evidence = {
        "mode": "flow-text-monthly",
        "items": [
            {"key": "motif", "status": "ok", "text": "主要なモチーフの出現回数を上に反映しました。"},
            {"key": "center_shift", "status": "ok", "text": "重心の移動は段階的に進みました。"},
        ],
    }
    if not all(unique) or not unique:
        evidence["items"][-1] = {
            "key": "center_shift",
            "status": "ok" if pivot is not None else "insufficient",
            "text": (f"第{pivot}週と第{pivot + 1}週の記録を比較しました。" if pivot is not None
                     else "隣り合う週で、中心となる感情が別の感情に変わったとは確認できませんでした。"),
        }
    return Narrative(
        type="monthly",
        period=period,
        structural_comment=structural_comment,
        gentle_comment=gentle_comment,
        next_points=next_points,
        evidence=evidence,
    )
