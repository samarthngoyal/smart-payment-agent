from __future__ import annotations

from dataclasses import dataclass
from typing import Dict
from .env_config import PaymentEnvConfig
from .policy import Action

@dataclass
class ExecResult:
    ok: bool
    applied: str
    previous: Dict[str, object]

class Executor:
    def __init__(self, env: PaymentEnvConfig):
        self.env = env

    def execute(self, action: Action) -> ExecResult:
        prev: Dict[str, object] = {}
        applied = ""

        if action.kind == "REROUTE":
            issuer = str(action.params["issuer"])
            new_route = str(action.params["to"])
            prev["route"] = self.env.get_route(issuer)
            self.env.apply_reroute(issuer, new_route)
            applied = f"REROUTE {issuer}: {prev['route']} -> {new_route}"
            return ExecResult(True, applied, prev)

        if action.kind == "TUNE_RETRY":
            issuer = str(action.params["issuer"])
            prev["retry"] = self.env.get_retry(issuer).copy()
            self.env.apply_retry_tune(issuer, int(action.params["max_retries"]), int(action.params["backoff_ms"]))
            applied = f"TUNE_RETRY {issuer}: {prev['retry']} -> {self.env.get_retry(issuer)}"
            return ExecResult(True, applied, prev)

        if action.kind == "GLOBAL_RETRY_TUNE":
            for issuer in list(self.env.routing.keys()):
                prev[issuer] = self.env.get_retry(issuer).copy()
                self.env.apply_retry_tune(issuer, int(action.params["max_retries"]), int(action.params["backoff_ms"]))
            applied = f"GLOBAL_RETRY_TUNE applied to {len(prev)} issuers"
            return ExecResult(True, applied, prev)

        if action.kind == "SUPPRESS":
            issuer = str(action.params.get("issuer", "*"))
            method = str(action.params["method"])
            ttl = int(action.params["ttl_sec"])
            key = (issuer, method)
            prev["suppression_prev"] = self.env.suppression.get(key)
            self.env.apply_suppress(issuer, method, ttl)
            applied = f"SUPPRESS ({issuer},{method}) for {ttl}s"
            return ExecResult(True, applied, prev)

        if action.kind == "REROUTE_ROUTE":
            from_r = str(action.params["from"])
            to_r = str(action.params["to"])
            affected = 0
            for issuer, r in list(self.env.routing.items()):
                if r == from_r:
                    prev[issuer] = r
                    self.env.apply_reroute(issuer, to_r)
                    affected += 1
            applied = f"REROUTE_ROUTE {from_r}->{to_r} affected={affected}"
            return ExecResult(True, applied, prev)

        if action.kind == "ALERT":
            applied = f"ALERT {action.params.get('channel','ops')}: {action.params.get('msg','')}"
            return ExecResult(True, applied, prev)

        return ExecResult(False, "UNKNOWN_ACTION", prev)

    def rollback(self, action: Action, exec_result: ExecResult):
        if action.kind == "REROUTE":
            issuer = str(action.params["issuer"])
            old = exec_result.previous.get("route")
            if old:
                self.env.apply_reroute(issuer, str(old))

        elif action.kind == "TUNE_RETRY":
            issuer = str(action.params["issuer"])
            old = exec_result.previous.get("retry")
            if old:
                self.env.apply_retry_tune(issuer, int(old["max_retries"]), int(old["backoff_ms"]))

        elif action.kind == "SUPPRESS":
            issuer = str(action.params.get("issuer", "*"))
            method = str(action.params["method"])
            key = (issuer, method)
            old = exec_result.previous.get("suppression_prev", None)
            if old is None:
                if key in self.env.suppression:
                    del self.env.suppression[key]
            else:
                self.env.suppression[key] = float(old)
