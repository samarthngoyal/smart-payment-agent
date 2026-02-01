from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict
from .policy import Action

@dataclass
class BanditArm:
    value: float = 0.0
    n: int = 0

class BanditLearner:
    def __init__(self, epsilon: float = 0.10):
        self.epsilon = epsilon
        self.q: Dict[str, Dict[str, BanditArm]] = {}

    def score(self, hyp: str, action_kind: str) -> float:
        return self.q.get(hyp, {}).get(action_kind, BanditArm()).value

    def update(self, hyp: str, action_kind: str, reward: float):
        self.q.setdefault(hyp, {})
        arm = self.q[hyp].setdefault(action_kind, BanditArm())
        arm.n += 1
        arm.value += (reward - arm.value) / arm.n

    def choose(self, hyp: str, candidates: list[Action]) -> Action:
        if random.random() < self.epsilon:
            return random.choice(candidates)
        best = candidates[0]
        best_v = -1e9
        for c in candidates:
            v = self.score(hyp, c.kind)
            if v > best_v:
                best_v = v
                best = c
        return best
