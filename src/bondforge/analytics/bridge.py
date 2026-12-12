"""Link a fitted clean-price demand elasticity to a rate shock, through the bond's own duration.

For fixed settlement accrued interest is constant, so d ln P_clean = dP_dirty / P_clean and
    d ln Q / d(shock) = beta * dlnP_clean = -beta * D * P_dirty / P_clean
where D is the (dirty-price) duration of the same shocked variable (curve or periodic yield).
The result inherits the association/identification caveat of beta.
"""

from __future__ import annotations

import math
from typing import Any

from bondforge.errors import NumericalError


def demand_bridge(
    beta: float, dirty: float, clean: float, duration: float, shock_kind: str = "curve", shock_bp: float = 1.0
) -> dict[str, Any]:
    if not clean > 0:
        raise NumericalError("clean price must be positive for the demand bridge")
    if shock_kind not in ("curve", "yield"):
        raise ValueError("shock_kind must be 'curve' or 'yield'")
    dlnq = float(-beta * duration * dirty / clean)  # per unit (1.00 = 100%) of rate
    return {
        "shock": f"+{shock_bp:g} bp {shock_kind} rate",
        "demand_change_pct_linear": 100 * dlnq * shock_bp / 10_000,
        "d_ln_q_d_rate": dlnq,
        "duration_used": duration,
        "caveat": "model-implied association from the fitted elasticity; not a causal estimate unless price variation is exogenous",
    }


def finite_shock_demand(beta: float, clean_old: float, clean_new: float) -> dict[str, float]:
    """Fractional change of the fitted (geometric-mean) quantity for a repriced shock, on the clean-price basis:
    expm1(beta * ln(P_new / P_old)). Both clean prices must be positive (the model is in log price)."""
    if not (clean_old > 0 and clean_new > 0):
        raise NumericalError(
            f"clean prices must be positive for the log-price demand response (old {clean_old:.6g}, new {clean_new:.6g})"
        )
    try:
        frac = math.expm1(beta * math.log(clean_new / clean_old))
    except (OverflowError, ValueError, ZeroDivisionError) as e:
        raise NumericalError("demand response is not representable in float64 for this price change") from e
    if not (math.isfinite(frac) and math.isfinite(1.0 + frac) and math.isfinite(100.0 * frac)):
        raise NumericalError("demand response is not finite in float64 for this price change")
    return {"demand_ratio": 1.0 + frac, "demand_change_pct": 100.0 * frac}


def finite_shock_demand_ratio(beta: float, clean_old: float, clean_new: float) -> float:
    """Q_new/Q_old = (P_new/P_old)^beta on the clean-price basis (reprice, then apply)."""
    return finite_shock_demand(beta, clean_old, clean_new)["demand_ratio"]


def finite_shock_demand_interval(beta_ci: tuple[float, float], clean_old: float, clean_new: float) -> dict[str, object]:
    """Uncertainty of the MODELLED mean response to a fixed price ratio r = P_new/P_old, from the confidence interval of
    beta: ratio = r**beta = exp(beta ln r). The map is monotone in beta but its direction depends on the sign of ln r
    (increasing if r > 1, decreasing if r < 1), so the transformed endpoints are SORTED, not assumed to keep their order.
    This is the uncertainty of the fitted mean (geometric-mean quantity) given beta; it is not a prediction interval for
    realised quantity, and it takes the scenario prices as given (market-scenario uncertainty is not modelled)."""
    lo_b, hi_b = beta_ci
    if not (math.isfinite(lo_b) and math.isfinite(hi_b) and lo_b <= hi_b):
        raise NumericalError(f"beta confidence interval must be finite and ordered, got ({lo_b}, {hi_b})")
    ends = sorted(finite_shock_demand(b, clean_old, clean_new)["demand_ratio"] for b in (lo_b, hi_b))
    return {
        "demand_ratio_ci_95": ends,
        "demand_change_pct_ci_95": [100.0 * (e - 1.0) for e in ends],
        "ci_scope": "uncertainty of beta propagated to the modelled mean response; not a prediction interval",
    }
