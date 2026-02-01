from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Tuple, Optional

@dataclass
class PaymentEnvConfig:
    routing: Dict[str, str] = field(default_factory=dict)
    retry_policy: Dict[str, Dict[str, int]] = field(default_factory=dict)
    suppression: Dict[Tuple[str, str], float] = field(default_factory=dict)

    def is_suppressed(self, issuer: str, method: str, now: Optional[float] = None) -> bool:
        now = now if now is not None else time.time()
        keys = [(issuer, method), ("*", method)]  # wildcard global suppression
        for k in keys:
            if k in self.suppression:
                if self.suppression[k] <= now:
                    del self.suppression[k]
                else:
                    return True
        return False

    def get_route(self, issuer: str) -> str:
        return self.routing.get(issuer, "route_A")

    def get_retry(self, issuer: str) -> Dict[str, int]:
        return self.retry_policy.get(issuer, {"max_retries": 2, "backoff_ms": 200})

    def apply_reroute(self, issuer: str, new_route: str):
        self.routing[issuer] = new_route

    def apply_retry_tune(self, issuer: str, max_retries: int, backoff_ms: int):
        self.retry_policy[issuer] = {"max_retries": int(max_retries), "backoff_ms": int(backoff_ms)}

    def apply_suppress(self, issuer: str, method: str, ttl_sec: int):
        self.suppression[(issuer, method)] = time.time() + int(ttl_sec)
