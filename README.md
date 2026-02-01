# Smart Payment Ops Agent (Fully Simulated)

A fully simulated **agentic AI system** that performs:

**Observe → Reason → Decide → Act → Learn** loop for payment operations.

## What it demonstrates
- Observe: simulated streaming payments (status, latency, issuer, method, route, retries, error codes)
- Reason: EWMA anomaly detection + hypothesis ranking with confidence + evidence
- Decide: utility-based policy (trade-offs: success vs latency vs risk/friction)
- Act: reroute / retry tuning / **global method suppression** (issuer="*") with guardrails + rollback
- Learn: epsilon-greedy bandit updates action preference based on reward
- Audit: logs decisions to SQLite (agent_audit.db)

## Run (Dashboard)
pip install -r requirements.txt
python -m uvicorn app.server:app --reload

Open: http://127.0.0.1:8000

## Run (Console)
python -m app.main

## Note about SUPPRESS
Suppressed events are treated as controlled friction (blocked attempts).
fail_rate is computed only on attempted transactions, and suppressed_share tracks friction.
