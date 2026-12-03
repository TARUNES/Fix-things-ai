"""Aggregate call metrics from stored session documents. Pure functions, no I/O."""

from __future__ import annotations

import math
import statistics


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile. Returns None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def compute_metrics(sessions: list[dict]) -> dict:
    ended = [s for s in sessions if s.get("status") == "ended"]
    ttfa = [v for s in sessions for v in s.get("latencies_ms", [])]
    with_retrieval = [s for s in sessions if s.get("retrieval_status")]
    hit = [s for s in with_retrieval if s["retrieval_status"] == "ok"]
    costs = [s["cost_inr"] for s in sessions if s.get("cost_inr") is not None]
    completed = [s for s in ended if s.get("outcome") in ("completed", "completed_partial")]
    by_day: dict[str, int] = {}
    for s in sessions:
        day = (s.get("started_at") or "")[:10]
        if day:
            by_day[day] = by_day.get(day, 0) + 1
    ordered = sorted(sessions, key=lambda s: s.get("started_at", ""))
    trend = [round(statistics.median(s["latencies_ms"])) for s in ordered[-30:]
             if s.get("latencies_ms")]
    return {
        "sessions": len(sessions),
        "ttfa_p50_ms": percentile(ttfa, 50),
        "ttfa_p95_ms": percentile(ttfa, 95),
        "ttfa_samples": len(ttfa),
        "completion_rate": (len(completed) / len(ended)) if ended else None,
        "source_hit_rate": (len(hit) / len(with_retrieval)) if with_retrieval else None,
        "escalations": sum(len(s.get("escalations", [])) for s in sessions),
        "hazard_calls": sum(1 for s in sessions if s.get("hazard")),
        "avg_cost_inr": (sum(costs) / len(costs)) if costs else None,
        "cost_configured": bool(costs),
        "avg_duration_s": (statistics.mean(s["duration_s"] for s in ended if s.get("duration_s"))
                           if any(s.get("duration_s") for s in ended) else None),
        "ttfa_trend_ms": trend,
        "calls_by_day": dict(sorted(by_day.items())[-14:]),
        "outcomes": {o: sum(1 for s in ended if s.get("outcome") == o)
                     for o in sorted({s.get("outcome", "") for s in ended})},
    }
