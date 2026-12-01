"""Sequential stopping for a vehicle's ensemble: Wald's SPRT with an indifference region, and the interval rule.

SPRT: Wald (1945, Ann. Math. Stat. 16). H0: P(fail) = p0 against H1: P(fail) = p1 (p0 < p1); after k failures in n runs
LLR = k ln(p1/p0) + (n-k) ln((1-p1)/(1-p0)); accept H1 at LLR >= ln((1-beta)/alpha), accept H0 at LLR <= ln(beta/(1-alpha)).
The indifference region (p0, p1) around a cut-off is Younes & Simmons (2006, Information and Computation 204):
true P(fail) inside it may go either way; outside it the error rates are alpha (wrongly says no-go) and beta.
"accept_go" means H0 (P(fail) low); "accept_nogo" means H1 (P(fail) high). Test one cut-off at a time: GO cut 0.10,
NO-GO cut 0.40 (the defaults; `intervals.set_thresholds` takes them from the mission, see intervals.py), e.g. `sprt_indifference(0.10, 0.05)` -> (0.05, 0.15).
"""
from __future__ import annotations

import math
from typing import Any

from . import intervals

STOP_CONF = 0.95        # the confidence of the interval the stopper reads; the report's "decided" uses the same one


def sprt_indifference(cut: float, delta: float) -> tuple[float, float]:
    """(p0, p1) = (cut - delta, cut + delta): the indifference region around a P(fail) cut-off. Both ends are probabilities, 0 < p0 < p1 < 1, which is what
    `sprt_decide` asks of them (round 20, M-9: a negative delta gave the ends the wrong way round, a NaN gave NaN)."""
    if not (intervals._unit(cut) and intervals._real(delta) and abs(delta) < 1 and 0 < cut - delta < cut + delta < 1):    # a huge int: an OverflowError
        raise ValueError(f"need 0 < cut - delta < cut + delta < 1, got cut={cut}, delta={delta}")
    return cut - delta, cut + delta


def sprt_decide(k: int, n: int, p0: float, p1: float, alpha: float = 0.05, beta: float = 0.05) -> str:
    """"accept_go" | "accept_nogo" | "continue" for k failures in n runs. `k` and `n` are counts: an `int` or a numpy integer, not a bool or a float
    (`intervals._count`, the rule of the interval functions: round 18 merge, job 2 (e)), taken as Python ints so a narrow numpy integer cannot wrap; `k` is
    a count of the `n` runs, so 0 <= k <= n (round 19, M-8: `sprt_decide(5, 3, ...)` was answered). `p0`, `p1`, `alpha` and `beta` are probabilities, 0 to 1
    exclusive."""
    k, n = intervals._count(k, "k"), intervals._count(n, "n")
    if not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k}, n={n}")
    if not (intervals._unit(p0) and intervals._unit(p1) and p0 < p1):
        raise ValueError("need 0 < p0 < p1 < 1")
    if not (intervals._unit(alpha) and intervals._unit(beta)):      # round 20, M-9: alpha 0 was a ZeroDivisionError, -1 and beta 1 a math domain error
        raise ValueError(f"need 0 < alpha < 1 and 0 < beta < 1, got alpha={alpha}, beta={beta}")
    up = p1 / p0
    lr = math.log(up) if math.isfinite(up) else math.log(p1) - math.log(p0)     # p0 under 5.6e-309: the ratio is inf, and 0 * inf at k = 0 a NaN
    llr = k * lr + (n - k) * math.log((1 - p1) / (1 - p0))
    if llr >= math.log((1 - beta) / alpha):
        return "accept_nogo"
    if llr <= math.log(beta / (1 - alpha)):
        return "accept_go"
    return "continue"


def ensemble_stop(k_fail: int, n: int, conf: float = STOP_CONF, n_min: int = 0, n_max: int | None = None) -> dict[str, Any]:
    """Called by Stage 1 between batches. Stop when the Wilson interval is wholly inside GO or NO-GO.

    `n_min` (`budget.N_MIN`: 73 for 4h and overnight, 32 for quick, 8 for ci, and lowered to `n_max` by the planner when the cap is smaller) stops
    it ending before that size; `n_max` is the budget cap and ends
    the ensemble with whatever `intervals.verdict` says. Repeated looks at a fixed-sample interval inflate its error
    rate slightly; the interval is wide (conf 0.95) and the SPRT above is the test with controlled error.
    """
    k_fail, n = intervals._check(k_fail, n, conf)       # before the `n_min` test: `ensemble_stop(5, 3, n_min=10)` was answered (round 20, M-9)
    n_min = intervals._count(n_min, "n_min")
    n_max = None if n_max is None else intervals._count(n_max, "n_max")
    region = intervals.interval_region(k_fail, n, conf) if n >= n_min else None
    if region:
        return dict(stop=True, verdict=region, reason="interval inside " + region)
    if n_max is not None and n >= n_max:
        return dict(stop=True, verdict=intervals.verdict(k_fail, n)["verdict"], reason="n_max reached")
    return dict(stop=False, verdict=None, reason="interval straddles a cut-off")
