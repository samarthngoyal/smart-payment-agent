from __future__ import annotations

from collections import deque, defaultdict
from typing import Deque, Dict, Any, Tuple
from .models import PaymentEvent

class RollingStats:
    def __init__(self, window_sec: int):
        self.window_sec = window_sec
        self.events: Deque[PaymentEvent] = deque()

    def add(self, e: PaymentEvent):
        self.events.append(e)
        self._evict(e.ts)

    def _evict(self, now_ts: float):
        cutoff = now_ts - self.window_sec
        while self.events and self.events[0].ts < cutoff:
            self.events.popleft()

    def snapshot(self, now_ts: float) -> Dict[str, Any]:
        self._evict(now_ts)
        n = len(self.events)
        if n == 0:
            return {"count":0,"attempts":0,"fail_rate":0.0,"avg_latency":0.0,"retry_rate":0.0,"suppressed_share":0.0,"errors":{}}

        suppressed_count = sum(1 for e in self.events if e.error_code == "SUPPRESSED")
        attempted = [e for e in self.events if e.error_code != "SUPPRESSED"]
        attempts = len(attempted)

        fails = sum(1 for e in attempted if e.status == "FAIL")
        fail_rate = (fails / attempts) if attempts > 0 else 0.0

        avg_lat = (sum(e.latency_ms for e in attempted) / attempts) if attempts > 0 else 0.0
        retry_rate = (sum(1 for e in attempted if e.retry_count > 0) / attempts) if attempts > 0 else 0.0

        errors = defaultdict(int)
        for e in attempted:
            if e.error_code:
                errors[e.error_code] += 1
        if suppressed_count > 0:
            errors["SUPPRESSED"] = suppressed_count

        return {
            "count": n,
            "attempts": attempts,
            "fail_rate": fail_rate,
            "avg_latency": avg_lat,
            "retry_rate": retry_rate,
            "suppressed_share": suppressed_count / n,
            "errors": dict(errors)
        }

class FeatureStore:
    def __init__(self, window_sec: int = 60):
        self.global_stats = RollingStats(window_sec)
        self.by_issuer = defaultdict(lambda: RollingStats(window_sec))
        self.by_method = defaultdict(lambda: RollingStats(window_sec))
        self.by_route  = defaultdict(lambda: RollingStats(window_sec))

    def update(self, e: PaymentEvent):
        self.global_stats.add(e)
        self.by_issuer[e.issuer].add(e)
        self.by_method[e.payment_method].add(e)
        self.by_route[e.route].add(e)

    def snapshot_all(self, now_ts: float) -> Dict[str, Any]:
        return {
            "global": self.global_stats.snapshot(now_ts),
            "issuer": {k: v.snapshot(now_ts) for k, v in self.by_issuer.items()},
            "method": {k: v.snapshot(now_ts) for k, v in self.by_method.items()},
            "route":  {k: v.snapshot(now_ts) for k, v in self.by_route.items()},
        }
