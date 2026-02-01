from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .env_config import PaymentEnvConfig
from .simulator import payment_simulator, Incident
from .feature_store import FeatureStore
from .detectors import DetectorSuite, Signal
from .hypotheses import rank_hypotheses
from .policy import propose_actions, choose_action
from .guardrails import Guardrails
from .executor import Executor
from .memory import AuditLog
from .evaluator import compute_reward
from .learner import BanditLearner

app = FastAPI(title="Smart Payment Ops Agent")

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

state = {
    "snapshot": {},
    "routing": {},
    "retry_policy": {},
    "last_action": None,
    "last_hypothesis": None,
}

class RollbackManager:
    def __init__(self, executor: Executor, audit: AuditLog, min_reward: float = 0.0):
        self.executor = executor
        self.audit = audit
        self.min_reward = min_reward
        self.pending = []

    def track(self, hyp_name: str, conf: float, action, exec_result, pre_global):
        if action.kind == "ALERT":
            return
        self.pending.append({
            "hyp": hyp_name,
            "conf": conf,
            "action": action,
            "exec": exec_result,
            "ts": time.time(),
            "pre": pre_global
        })

    def check(self, post_global):
        now = time.time()
        still = []
        for item in self.pending:
            if now - item["ts"] < 45:
                still.append(item)
                continue

            reward = compute_reward(item["pre"], post_global)
            if reward < self.min_reward:
                self.executor.rollback(item["action"], item["exec"])
                self.audit.log(
                    event="ROLLBACK",
                    hypothesis=item["hyp"],
                    confidence=item["conf"],
                    action_kind=item["action"].kind,
                    action_params=item["action"].params,
                    rationale="Rollback due to insufficient improvement",
                    guardrail="AUTO",
                    exec_applied=f"ROLLED BACK: {item['exec'].applied}",
                    pre_metrics=item["pre"],
                    post_metrics=post_global,
                    reward=reward,
                    rollback=1,
                )
        self.pending = still

async def inject_incidents(incident: Incident):
    # Warmup baseline first
    await asyncio.sleep(20)

    incident.issuer_degrade["HDFC"] = 0.20
    await asyncio.sleep(20)

    incident.method_degrade["UPI"] = 0.25  # should trigger METHOD_FATIGUE → SUPPRESS (*, UPI)
    await asyncio.sleep(20)

    incident.route_degrade["route_A"] = 0.12
    await asyncio.sleep(20)

    incident.retry_storm = True
    incident.latency_mult = 2.2

def fallback_signals(snapshot) -> list[Signal]:
    """
    If KPIs are clearly unhealthy but detector didn't spike,
    synthesize a signal from the worst-performing dimension.
    This keeps the agent loop alive in demos while staying context-aware.
    """
    g = snapshot.get("global", {})
    if g.get("attempts", 0) < 300:
        return []

    fail = float(g.get("fail_rate", 0.0))
    lat  = float(g.get("avg_latency", 0.0))
    retry = float(g.get("retry_rate", 0.0))

    # If system is healthy, don't force reasoning
    if fail < 0.08 and lat < 500 and retry < 0.25:
        return []

    signals: list[Signal] = []

    # Prefer strongest symptom
    if retry > 0.30 and lat > 650:
        sev = min(1.0, (retry - 0.30) / 0.25)
        signals.append(Signal("retry_storm", "global", sev, "retry_rate", retry, 0.30))
        return signals

    # Find worst issuer/method/route by fail_rate
    def worst_item(section: str):
        items = list(snapshot.get(section, {}).items())
        if not items:
            return None, None
        best_k, best_v = None, None
        best_fail = -1.0
        for k, v in items:
            if v.get("attempts", 0) < 50:
                continue
            fr = float(v.get("fail_rate", 0.0))
            if fr > best_fail:
                best_fail = fr
                best_k, best_v = k, v
        return best_k, best_v

    issuer, im = worst_item("issuer")
    method, mm = worst_item("method")
    route, rm  = worst_item("route")

    candidates = []
    if issuer and im: candidates.append(("issuer_fail_spike", issuer, float(im.get("fail_rate", 0.0))))
    if method and mm: candidates.append(("method_fail_spike", method, float(mm.get("fail_rate", 0.0))))
    if route and rm:  candidates.append(("route_fail_spike", route,  float(rm.get("fail_rate", 0.0))))

    if not candidates:
        return []

    kind, key, cur = max(candidates, key=lambda x: x[2])
    base = max(0.01, cur - 0.06)  # synthetic baseline for evidence
    sev = min(1.0, max(0.0, (cur - 0.08) / 0.15))

    signals.append(Signal(kind, key, sev, "fail_rate", cur, base))
    return signals

async def agent_loop(queue: asyncio.Queue, env: PaymentEnvConfig):
    fs = FeatureStore(window_sec=60)
    detectors = DetectorSuite(alpha=0.20)
    guardrails = Guardrails(cooldown_sec=120, suppress_confidence=0.88)
    executor = Executor(env)
    audit = AuditLog("agent_audit.db")
    learner = BanditLearner(epsilon=0.10)
    rollback_mgr = RollbackManager(executor, audit, min_reward=0.0)

    last_decision_ts = 0.0

    while True:
        e = await queue.get()
        fs.update(e)

        now = time.time()
        snap = fs.snapshot_all(now)

        state["snapshot"] = snap
        state["routing"] = dict(env.routing)
        state["retry_policy"] = dict(env.retry_policy)

        # Try detector first
        signals = detectors.check(snap)

        # If no spikes, use fallback when KPIs are clearly unhealthy
        if not signals:
            signals = fallback_signals(snap)

        if not signals:
            rollback_mgr.check(snap["global"])
            continue

        hyps = rank_hypotheses(signals, snap)
        if not hyps:
            rollback_mgr.check(snap["global"])
            continue

        if now - last_decision_ts < 2.0:
            rollback_mgr.check(snap["global"])
            continue

        top = hyps[0]
        candidates = propose_actions(top)
        if not candidates:
            rollback_mgr.check(snap["global"])
            continue

        action = learner.choose(top.name, candidates) or choose_action(candidates)

        context = {"recent_avg_amount": 1800.0}
        gd = guardrails.check(action, top.confidence, context)

        state["last_hypothesis"] = {
            "name": top.name,
            "confidence": top.confidence,
            "severity": top.severity,
            "evidence": top.evidence,
        }

        if not gd.allowed:
            state["last_action"] = {"kind": action.kind, "blocked": True, "reason": gd.reason}
            last_decision_ts = now
            continue

        pre_global = snap["global"]
        exec_result = executor.execute(action)
        guardrails.mark_change(action)

        state["last_action"] = {"kind": action.kind, "blocked": False, "applied": exec_result.applied}

        await asyncio.sleep(3)
        post_global = fs.snapshot_all(time.time())["global"]
        reward = compute_reward(pre_global, post_global)
        learner.update(top.name, action.kind, reward)

        audit.log(
            event="DECISION",
            hypothesis=top.name,
            confidence=top.confidence,
            action_kind=action.kind,
            action_params=action.params,
            rationale=f"{action.rationale} | Evidence: {'; '.join(top.evidence)}",
            guardrail=f"{gd.autonomy}:{gd.reason}",
            exec_applied=exec_result.applied,
            pre_metrics=pre_global,
            post_metrics=post_global,
            reward=reward,
            rollback=0,
        )

        rollback_mgr.track(top.name, top.confidence, action, exec_result, pre_global)
        rollback_mgr.check(post_global)

        last_decision_ts = now

@app.on_event("startup")
async def _startup():
    env = PaymentEnvConfig(
        routing={"HDFC": "route_A", "ICICI": "route_A", "SBI": "route_A", "AXIS": "route_A"},
        retry_policy={
            "HDFC": {"max_retries": 2, "backoff_ms": 220},
            "ICICI": {"max_retries": 2, "backoff_ms": 200},
            "SBI": {"max_retries": 2, "backoff_ms": 200},
            "AXIS": {"max_retries": 2, "backoff_ms": 200},
        },
    )
    incident = Incident()
    q: asyncio.Queue = asyncio.Queue(maxsize=5000)

    asyncio.create_task(payment_simulator(q, env, incident, rate_per_sec=140))
    asyncio.create_task(agent_loop(q, env))
    asyncio.create_task(inject_incidents(incident))

@app.get("/", response_class=HTMLResponse)
def home():
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")

@app.get("/api/metrics")
def metrics():
    snap = state.get("snapshot", {})
    return JSONResponse({
        "global": snap.get("global", {}),
        "routing": state.get("routing", {}),
        "retry_policy": state.get("retry_policy", {}),
        "last_hypothesis": state.get("last_hypothesis"),
        "last_action": state.get("last_action"),
    })

@app.get("/api/audit/latest")
def audit_latest(limit: int = 10):
    db = sqlite3.connect("agent_audit.db")
    rows = db.execute(
        "SELECT ts, event, hypothesis, confidence, action_kind, action_params, exec_applied, reward, rollback "
        "FROM audit ORDER BY id DESC LIMIT ?",
        (limit,)
    ).fetchall()
    db.close()

    out = []
    for r in rows:
        out.append({
            "ts": r[0],
            "event": r[1],
            "hypothesis": r[2],
            "confidence": r[3],
            "action_kind": r[4],
            "action_params": json.loads(r[5] or "{}"),
            "exec_applied": r[6],
            "reward": r[7],
            "rollback": r[8],
        })
    return JSONResponse(out)
