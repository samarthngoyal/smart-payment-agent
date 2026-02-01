from __future__ import annotations

import sqlite3
import json
import time
from typing import Optional, Dict, Any

class AuditLog:
    def __init__(self, path: str = "agent_audit.db"):
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL,
                event TEXT,
                hypothesis TEXT,
                confidence REAL,
                action_kind TEXT,
                action_params TEXT,
                rationale TEXT,
                guardrail TEXT,
                exec_applied TEXT,
                pre_metrics TEXT,
                post_metrics TEXT,
                reward REAL,
                rollback INTEGER
            );
            """
        )
        self.conn.commit()

    def log(
        self,
        event: str,
        hypothesis: str,
        confidence: float,
        action_kind: str,
        action_params: Dict[str, Any],
        rationale: str,
        guardrail: str,
        exec_applied: str,
        pre_metrics: Optional[Dict[str, Any]] = None,
        post_metrics: Optional[Dict[str, Any]] = None,
        reward: Optional[float] = None,
        rollback: int = 0
    ):
        self.conn.execute(
            "INSERT INTO audit (ts, event, hypothesis, confidence, action_kind, action_params, rationale, guardrail, exec_applied, pre_metrics, post_metrics, reward, rollback) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                time.time(),
                event,
                hypothesis,
                float(confidence),
                action_kind,
                json.dumps(action_params),
                rationale,
                guardrail,
                exec_applied,
                json.dumps(pre_metrics or {}),
                json.dumps(post_metrics or {}),
                None if reward is None else float(reward),
                int(rollback),
            ),
        )
        self.conn.commit()

    def close(self):
        self.conn.close()
