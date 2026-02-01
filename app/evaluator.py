from __future__ import annotations
from typing import Dict, Any

def compute_reward(pre: Dict[str, Any], post: Dict[str, Any]) -> float:
    pre_fail = float(pre.get("fail_rate", 0.0))
    post_fail = float(post.get("fail_rate", 0.0))
    pre_lat = float(pre.get("avg_latency", 0.0))
    post_lat = float(post.get("avg_latency", 0.0))
    pre_sup = float(pre.get("suppressed_share", 0.0))
    post_sup = float(post.get("suppressed_share", 0.0))

    fail_improve = pre_fail - post_fail
    lat_penalty = max(0.0, post_lat - pre_lat) / 1000.0
    friction_penalty = max(0.0, post_sup - pre_sup)

    return 1.0 * fail_improve - 0.2 * lat_penalty - 0.3 * friction_penalty
