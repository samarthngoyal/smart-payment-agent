from __future__ import annotations

import asyncio
import time
import random

from .env_config import PaymentEnvConfig
from .simulator import payment_simulator, Incident
from .feature_store import FeatureStore
from .detectors import DetectorSuite
from .hypotheses import rank_hypotheses
from .policy import propose_actions, choose_action
from .guardrails import Guardrails
from .executor import Executor
from .memory import AuditLog
from .evaluator import compute_reward
from .learner import BanditLearner

def pretty(ts: float) -> str:
    return time.strftime('%H:%M:%S', time.localtime(ts))

class RollbackManager:
    def __init__(self, executor: Executor, audit: AuditLog, min_reward: float = 0.0):
        self.executor = executor
        self.audit = audit
        self.min_reward = min_reward
        self.pending = []

    def track(self, hyp_name: str, conf: float, action, exec_result, pre_global):
        if action.kind == 'ALERT':
            return
        self.pending.append({'hyp': hyp_name, 'conf': conf, 'action': action, 'exec': exec_result, 'ts': time.time(), 'pre': pre_global})

    def check(self, post_global):
        now = time.time()
        still = []
        for item in self.pending:
            if now - item['ts'] < 45:
                still.append(item)
                continue
            reward = compute_reward(item['pre'], post_global)
            if reward < self.min_reward:
                self.executor.rollback(item['action'], item['exec'])
                self.audit.log('ROLLBACK', item['hyp'], item['conf'],
                               item['action'].kind, item['action'].params,
                               'Rollback due to insufficient improvement',
                               'AUTO', f"ROLLED BACK: {item['exec'].applied}",
                               item['pre'], post_global, reward, 1)
                print(f"[{pretty(now)}] 🔁 ROLLBACK (reward={reward:.4f}) -> {item['exec'].applied}")
        self.pending = still

async def inject_incidents(incident: Incident):
    await asyncio.sleep(25)
    incident.issuer_degrade["HDFC"] = 0.20
    print("\n⚠️ Injected: HDFC issuer degradation (+20% fail)\n")

    await asyncio.sleep(25)
    incident.method_degrade["UPI"] = 0.25
    print("\n⚠️ Injected: UPI method fatigue (+25% fail) → triggers global SUPPRESS\n")

    await asyncio.sleep(25)
    incident.route_degrade["route_A"] = 0.12
    print("\n⚠️ Injected: route_A degradation (+12% fail)\n")

    await asyncio.sleep(25)
    incident.retry_storm = True
    incident.latency_mult = 2.2
    print("\n⚠️ Injected: retry storm + latency spike (x2.2)\n")

async def agent_loop(queue: asyncio.Queue, env: PaymentEnvConfig):
    fs = FeatureStore(window_sec=60)
    det = DetectorSuite(alpha=0.25)
    guard = Guardrails(cooldown_sec=120, suppress_confidence=0.88)
    execu = Executor(env)
    audit = AuditLog('agent_audit.db')
    learner = BanditLearner(epsilon=0.10)
    rollback = RollbackManager(execu, audit, min_reward=0.0)

    last_print = 0.0
    last_decision = 0.0

    while True:
        e = await queue.get()
        fs.update(e)
        now = time.time()
        snap = fs.snapshot_all(now)

        if now - last_print > 2.0:
            g = snap['global']
            print(f"[{pretty(now)}] attempts={g['attempts']} fail={g['fail_rate']:.2%} lat={g['avg_latency']:.0f}ms retry={g['retry_rate']:.2%} suppressed={g['suppressed_share']:.2%}")
            last_print = now

        signals = det.check(snap)
        if not signals:
            rollback.check(snap['global'])
            continue

        if now - last_decision < 2.0:
            rollback.check(snap['global'])
            continue

        hyps = rank_hypotheses(signals, snap)
        top = hyps[0]
        candidates = propose_actions(top)
        action = learner.choose(top.name, candidates) or choose_action(candidates)

        context = {'recent_avg_amount': 1800.0 + random.random()*900.0}
        gd = guard.check(action, top.confidence, context)
        if not gd.allowed:
            print(f"[{pretty(now)}] 🛑 Blocked {action.kind}: {gd.reason}")
            continue

        pre = snap['global']
        res = execu.execute(action)
        guard.mark_change(action)

        print(f"[{pretty(now)}] 🤖 {top.name} conf={top.confidence:.2f} sev={top.severity:.2f} -> {res.applied}")
        for ev in top.evidence[:2]:
            print(f"           evidence: {ev}")

        await asyncio.sleep(3)
        post = fs.snapshot_all(time.time())['global']
        reward = compute_reward(pre, post)
        learner.update(top.name, action.kind, reward)

        audit.log('DECISION', top.name, top.confidence, action.kind, action.params,
                  f"{action.rationale} | Evidence: {'; '.join(top.evidence)}",
                  f"{gd.autonomy}:{gd.reason}", res.applied, pre, post, reward, 0)

        rollback.track(top.name, top.confidence, action, res, pre)
        rollback.check(post)

        last_decision = now

async def main():
    env = PaymentEnvConfig(
        routing={'HDFC':'route_A','ICICI':'route_A','SBI':'route_A','AXIS':'route_A'},
        retry_policy={
            'HDFC':{'max_retries':2,'backoff_ms':220},
            'ICICI':{'max_retries':2,'backoff_ms':200},
            'SBI':{'max_retries':2,'backoff_ms':200},
            'AXIS':{'max_retries':2,'backoff_ms':200},
        }
    )
    incident = Incident()
    q = asyncio.Queue(maxsize=5000)

    await asyncio.gather(
        payment_simulator(q, env, incident, rate_per_sec=140),
        agent_loop(q, env),
        inject_incidents(incident),
    )

if __name__ == '__main__':
    asyncio.run(main())


