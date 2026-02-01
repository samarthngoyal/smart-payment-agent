from __future__ import annotations

import asyncio
import random
import time
from typing import Dict

from .models import PaymentEvent
from .env_config import PaymentEnvConfig

ERRORS = ["TIMEOUT", "ISSUER_DOWN", "ISSUER_THROTTLED", "NETWORK_ERROR", "METHOD_NOT_ALLOWED"]

class Incident:
    def __init__(self):
        self.issuer_degrade: Dict[str, float] = {}
        self.route_degrade: Dict[str, float] = {}
        self.method_degrade: Dict[str, float] = {}
        self.latency_mult: float = 1.0
        self.retry_storm: bool = False

async def payment_simulator(queue: asyncio.Queue, env: PaymentEnvConfig, incident: Incident, rate_per_sec: int = 140,
                            issuers=("HDFC","ICICI","SBI","AXIS"), merchants=("M1","M2","M3","M4","VIP")):
    dt = 1.0 / max(1, rate_per_sec)
    i = 0

    while True:
        await asyncio.sleep(dt)
        i += 1
        now = time.time()

        issuer = random.choice(issuers)
        merchant = random.choice(merchants)
        amount = float(random.choice([199, 349, 499, 999, 2499, 7999]))
        method = random.choice(["CARD", "UPI", "WALLET", "NETBANKING"])
        route = env.get_route(issuer)

        if env.is_suppressed(issuer, method, now):
            evt = PaymentEvent(ts=now, txn_id=f"T{i}", merchant_id=merchant, amount=amount,
                               issuer=issuer, payment_method=method, route=route,
                               latency_ms=int(80 * incident.latency_mult),
                               status="FAIL", error_code="SUPPRESSED", retry_count=0)
            await queue.put(evt)
            continue

        retry_cfg = env.get_retry(issuer)

        base_fail = 0.03
        base_fail += incident.issuer_degrade.get(issuer, 0.0)
        base_fail += incident.route_degrade.get(route, 0.0)
        base_fail += incident.method_degrade.get(method, 0.0)
        base_fail = min(max(base_fail, 0.0), 0.95)

        latency = random.randint(120, 420)
        latency = int(latency * incident.latency_mult)
        if incident.retry_storm:
            latency = int(latency * random.uniform(1.4, 2.5))

        status = "SUCCESS"
        error = None
        retry_count = 0

        if random.random() < base_fail:
            status = "FAIL"
            if incident.retry_storm or incident.issuer_degrade.get(issuer, 0.0) > 0.10:
                error = random.choice(["TIMEOUT","ISSUER_THROTTLED","NETWORK_ERROR"])
            else:
                error = random.choice(ERRORS)

            max_r = retry_cfg.get("max_retries", 2)
            backoff = retry_cfg.get("backoff_ms", 200)

            for _ in range(max_r):
                retry_count += 1
                latency += int(backoff * random.uniform(0.7, 1.4))

                recover_prob = 0.35
                if incident.retry_storm:
                    recover_prob *= 0.55

                if random.random() < recover_prob and random.random() > base_fail:
                    status = "SUCCESS"
                    error = None
                    break

        evt = PaymentEvent(ts=now, txn_id=f"T{i}", merchant_id=merchant, amount=amount,
                           issuer=issuer, payment_method=method, route=route,
                           latency_ms=int(latency), status=status, error_code=error, retry_count=retry_count)
        await queue.put(evt)
