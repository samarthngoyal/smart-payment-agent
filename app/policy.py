from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from .hypotheses import Hypothesis

@dataclass
class Action:
    kind: str
    params: Dict[str, object]
    rationale: str
    expected_uplift: float
    expected_latency_delta: float
    risk: float

def propose_actions(h: Hypothesis) -> List[Action]:
    actions: List[Action] = []

    if h.name == "ISSUER_DEGRADATION":
        issuer = h.primary_key
        actions.append(Action("REROUTE", {"issuer": issuer, "to": "route_B"},
                              f"Reroute {issuer} to route_B due to issuer degradation.",
                              0.10 * h.confidence, +20, 0.18))
        actions.append(Action("TUNE_RETRY", {"issuer": issuer, "max_retries": 2, "backoff_ms": 450},
                              f"Increase backoff for {issuer} to reduce throttling/timeouts.",
                              0.05 * h.confidence, +80, 0.12))
        actions.append(Action("ALERT", {"channel": "ops", "msg": f"Issuer {issuer} degrading."},
                              "Notify ops.", 0.0, 0.0, 0.02))

    elif h.name == "ROUTE_DEGRADATION":
        route = h.primary_key
        to = "route_B" if route == "route_A" else "route_A"
        actions.append(Action("REROUTE_ROUTE", {"from": route, "to": to},
                              f"Shift issuers from {route} to {to} due to route degradation.",
                              0.08 * h.confidence, +10, 0.20))
        actions.append(Action("ALERT", {"channel": "ops", "msg": f"Route {route} degrading."},
                              "Notify ops.", 0.0, 0.0, 0.02))

    elif h.name == "METHOD_FATIGUE":
        method = h.primary_key
        actions.append(Action("SUPPRESS", {"issuer": "*", "method": method, "ttl_sec": 120},
                              f"Globally suppress {method} for 120s (guardrailed + rollback).",
                              0.40 * h.severity * h.confidence, 0.0, 0.40))
        actions.append(Action("ALERT", {"channel": "ops", "msg": f"Method {method} failing across issuers."},
                              "Notify ops.", 0.0, 0.0, 0.02))

    elif h.name == "RETRY_STORM":
        actions.append(Action("GLOBAL_RETRY_TUNE", {"max_retries": 1, "backoff_ms": 650},
                              "Reduce retry storm by limiting retries and increasing backoff.",
                              0.04 * h.confidence, -80, 0.25))
        actions.append(Action("ALERT", {"channel": "ops", "msg": "Retry storm detected."},
                              "Notify ops.", 0.0, 0.0, 0.02))

    return actions

def choose_action(candidates: List[Action], weights=None) -> Optional[Action]:
    if not candidates:
        return None
    if weights is None:
        weights = {"success": 1.0, "latency": 0.0025, "risk": 0.9}

    best = None
    best_u = -1e9
    for a in candidates:
        utility = (weights["success"] * a.expected_uplift
                   - weights["latency"] * max(0.0, a.expected_latency_delta)
                   - weights["risk"] * a.risk)
        if utility > best_u:
            best_u = utility
            best = a
    return best
