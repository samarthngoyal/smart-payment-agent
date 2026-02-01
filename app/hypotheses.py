from __future__ import annotations

from dataclasses import dataclass
from typing import List, Dict, Any
from .detectors import Signal

@dataclass
class Hypothesis:
    name: str
    confidence: float
    severity: float
    evidence: List[str]
    primary_key: str

def rank_hypotheses(signals: List[Signal], snapshot: Dict[str, Any]) -> List[Hypothesis]:
    hyps: List[Hypothesis] = []
    issuer_stats = snapshot.get("issuer", {})
    route_stats  = snapshot.get("route", {})
    method_stats = snapshot.get("method", {})
    global_stats = snapshot.get("global", {})

    for s in signals:
        if s.kind == "issuer_fail_spike":
            m = issuer_stats.get(s.key, {})
            errors = m.get("errors", {})
            total_err = max(1, sum(errors.values()) or 1)
            timeout_share = (errors.get("TIMEOUT", 0) + errors.get("ISSUER_THROTTLED", 0)) / total_err
            conf = min(0.95, 0.55 + 0.35 * s.severity + 0.15 * timeout_share)
            ev = [
                f"Issuer {s.key} fail_rate={s.current:.2%} vs baseline={s.baseline:.2%}",
                f"Issuer {s.key} avg_latency={m.get('avg_latency', 0):.0f}ms retry_rate={m.get('retry_rate', 0):.2%}",
                f"Error mix: {errors}",
            ]
            hyps.append(Hypothesis("ISSUER_DEGRADATION", conf, s.severity, ev, s.key))

        if s.kind == "route_fail_spike":
            m = route_stats.get(s.key, {})
            conf = min(0.92, 0.50 + 0.42 * s.severity)
            ev = [
                f"Route {s.key} fail_rate={s.current:.2%} vs baseline={s.baseline:.2%}",
                f"Route {s.key} avg_latency={m.get('avg_latency', 0):.0f}ms",
            ]
            hyps.append(Hypothesis("ROUTE_DEGRADATION", conf, s.severity, ev, s.key))

        if s.kind == "method_fail_spike":
            m = method_stats.get(s.key, {})
            conf = min(0.95, 0.50 + 0.45 * s.severity)
            ev = [
                f"Method {s.key} fail_rate={s.current:.2%} vs baseline={s.baseline:.2%}",
                f"Method {s.key} avg_latency={m.get('avg_latency', 0):.0f}ms retry_rate={m.get('retry_rate', 0):.2%}",
                f"Global suppressed_share={global_stats.get('suppressed_share', 0):.2%}",
            ]
            hyps.append(Hypothesis("METHOD_FATIGUE", conf, s.severity, ev, s.key))

        if s.kind == "retry_storm":
            conf = min(0.93, 0.55 + 0.35 * s.severity)
            ev = [
                f"Global retry_rate={global_stats.get('retry_rate', 0):.2%} avg_latency={global_stats.get('avg_latency', 0):.0f}ms",
                f"Global fail_rate={global_stats.get('fail_rate', 0):.2%}",
            ]
            hyps.append(Hypothesis("RETRY_STORM", conf, s.severity, ev, "global"))

    hyps.sort(key=lambda h: h.confidence, reverse=True)
    return hyps
