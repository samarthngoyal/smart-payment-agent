from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Any

@dataclass
class Signal:
    kind: str
    key: str
    severity: float  # 0..1
    metric: str
    current: float
    baseline: float

class EWMABaseline:
    def __init__(self, alpha: float = 0.25):
        self.alpha = alpha
        self.mean: Dict[str, float] = {}
        self.n: Dict[str, int] = {}

    def update(self, key: str, x: float):
        self.n[key] = self.n.get(key, 0) + 1
        if key not in self.mean:
            self.mean[key] = x
        else:
            self.mean[key] = self.alpha * x + (1 - self.alpha) * self.mean[key]

    def get(self, key: str, default: float) -> float:
        return self.mean.get(key, default)

    def count(self, key: str) -> int:
        return self.n.get(key, 0)

class DetectorSuite:
    """
    More sensitive + demo-friendly:
    - Requires a short baseline warmup per key (a few updates)
    - Triggers on absolute delta (cur - baseline) in addition to absolute thresholds
    """
    def __init__(
        self,
        alpha: float = 0.20,
        fail_threshold: float = 0.08,        # 8% fail rate is already bad in payments
        fail_delta: float = 0.05,            # +5% above baseline = suspicious
        latency_mult_threshold: float = 1.6,
        retry_threshold: float = 0.32,
        warmup_updates: int = 6              # baseline must see a few windows before alerting
    ):
        self.issuer_fail = EWMABaseline(alpha)
        self.route_fail  = EWMABaseline(alpha)
        self.method_fail = EWMABaseline(alpha)
        self.issuer_lat  = EWMABaseline(alpha)

        self.fail_threshold = fail_threshold
        self.fail_delta = fail_delta
        self.latency_mult_threshold = latency_mult_threshold
        self.retry_threshold = retry_threshold
        self.warmup_updates = warmup_updates

    def _severity(self, delta: float, scale: float = 0.15) -> float:
        return max(0.0, min(1.0, delta / scale))

    def check(self, snapshot: Dict[str, Any]) -> List[Signal]:
        signals: List[Signal] = []

        # Issuer fail + issuer latency
        for issuer, m in snapshot.get("issuer", {}).items():
            if m.get("attempts", 0) < 40:
                continue

            cur = float(m["fail_rate"])
            base = self.issuer_fail.get(issuer, cur)
            self.issuer_fail.update(issuer, cur)

            if self.issuer_fail.count(issuer) >= self.warmup_updates:
                if cur > self.fail_threshold and (cur - base) > self.fail_delta:
                    sev = self._severity(cur - base)
                    signals.append(Signal("issuer_fail_spike", issuer, sev, "fail_rate", cur, base))

            cur_lat = float(m["avg_latency"])
            base_lat = self.issuer_lat.get(issuer, cur_lat)
            self.issuer_lat.update(issuer, cur_lat)

            if self.issuer_lat.count(issuer) >= self.warmup_updates:
                if cur_lat > 450 and cur_lat > base_lat * self.latency_mult_threshold:
                    sev = self._severity((cur_lat - base_lat) / max(1.0, base_lat), scale=1.0)
                    signals.append(Signal("issuer_latency_spike", issuer, sev, "avg_latency", cur_lat, base_lat))

        # Route fail spike
        for route, m in snapshot.get("route", {}).items():
            if m.get("attempts", 0) < 60:
                continue

            cur = float(m["fail_rate"])
            base = self.route_fail.get(route, cur)
            self.route_fail.update(route, cur)

            if self.route_fail.count(route) >= self.warmup_updates:
                if cur > self.fail_threshold and (cur - base) > self.fail_delta:
                    sev = self._severity(cur - base)
                    signals.append(Signal("route_fail_spike", route, sev, "fail_rate", cur, base))

        # Method fail spike
        for method, m in snapshot.get("method", {}).items():
            if m.get("attempts", 0) < 60:
                continue

            cur = float(m["fail_rate"])
            base = self.method_fail.get(method, cur)
            self.method_fail.update(method, cur)

            if self.method_fail.count(method) >= self.warmup_updates:
                if cur > self.fail_threshold and (cur - base) > self.fail_delta:
                    sev = self._severity(cur - base)
                    signals.append(Signal("method_fail_spike", method, sev, "fail_rate", cur, base))

        # Global retry storm
        g = snapshot.get("global", {})
        if g.get("attempts", 0) > 200:
            if float(g.get("retry_rate", 0.0)) > self.retry_threshold and float(g.get("avg_latency", 0.0)) > 650:
                sev = self._severity(float(g["retry_rate"]) - self.retry_threshold, scale=0.25)
                signals.append(Signal("retry_storm", "global", sev, "retry_rate", float(g["retry_rate"]), self.retry_threshold))

        return signals
