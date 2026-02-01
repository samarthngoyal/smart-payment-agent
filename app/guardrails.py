from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict
from .policy import Action

@dataclass
class GuardrailDecision:
    allowed: bool
    reason: str
    autonomy: str

class Guardrails:
    def __init__(self, cooldown_sec: int = 120, suppress_confidence: float = 0.88):
        self.cooldown_sec = cooldown_sec
        self.suppress_confidence = suppress_confidence
        self.last_change_by_issuer: Dict[str, float] = {}
        self.last_global_suppress_ts: float = 0.0
        self.global_suppress_cooldown_sec: int = 300

    def check(self, action: Action, hypothesis_conf: float, context: Dict[str, object]) -> GuardrailDecision:
        now = time.time()

        if action.kind == "ALERT":
            return GuardrailDecision(True, "Alert always allowed", "AUTO")

        issuer = action.params.get("issuer")
        if isinstance(issuer, str) and issuer not in (None, "*"):
            last = self.last_change_by_issuer.get(issuer, 0.0)
            if now - last < self.cooldown_sec:
                left = int(self.cooldown_sec - (now - last))
                return GuardrailDecision(False, f"Cooldown active for {issuer} ({left}s left)", "AUTO")

        if action.kind == "SUPPRESS":
            if now - self.last_global_suppress_ts < self.global_suppress_cooldown_sec:
                left = int(self.global_suppress_cooldown_sec - (now - self.last_global_suppress_ts))
                return GuardrailDecision(False, f"Global suppression cooldown ({left}s left)", "AUTO")
            if hypothesis_conf < self.suppress_confidence:
                return GuardrailDecision(False, "Suppression requires human approval or higher confidence", "HUMAN_REQUIRED")

            recent_avg_amount = float(context.get("recent_avg_amount", 0.0))
            if recent_avg_amount > 4000:
                return GuardrailDecision(False, "High-value traffic: require human approval", "HUMAN_REQUIRED")

        return GuardrailDecision(True, "Allowed", "AUTO")

    def mark_change(self, action: Action):
        issuer = action.params.get("issuer")
        if isinstance(issuer, str) and issuer not in (None, "*"):
            self.last_change_by_issuer[issuer] = time.time()
        if action.kind == "SUPPRESS" and str(action.params.get("issuer", "*")) == "*":
            self.last_global_suppress_ts = time.time()
