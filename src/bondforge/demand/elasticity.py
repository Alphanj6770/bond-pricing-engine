"""Price elasticity of demand: log-log OLS with bond fixed effects and HC3 standard errors.

    log Q_i = alpha_bond + beta * log(P_clean_i) + theta' z_i + eps_i

`beta` is a conditional ASSOCIATION. It is a causal demand elasticity only if price variation is
exogenous; the output says so. Errors are assumed independent across observations.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats
from scipy.linalg import solve_triangular

from bondforge.errors import IdentificationError, ValidationError

REQUIRED_COLUMNS = ("observation_id", "bond_id", "observed_at", "clean_price_per_100", "quantity_demanded")
FORBIDDEN_COLUMNS = ("price_per_100", "dirty_price_per_100", "dirty_price")
MAX_BONDS = 500
MIN_RESIDUAL_DF = 10
MAX_CONDITION = 1e10
MAX_LEVERAGE = 1 - 1e-8
MIN_PRICE_VARIATION = 1e-12  # variance of log price left after projecting out the other regressors

IDENTIFICATION_ASSUMPTION = (
    "beta is the conditional association between log quantity and log clean price given bond fixed "
    "effects and the listed controls. It estimates a causal demand elasticity only if price variation is "
    "exogenous (e.g. randomised quotes). Errors are assumed independent across observations; HC3 "
    "does not correct for serial/cross-sectional dependence or endogeneity."
)


@dataclass(frozen=True)
class Observation:
    observation_id: str
    bond_id: str
    observed_at: datetime
    price: float
    quantity: float
    controls: tuple[float, ...]
    instruments: tuple[float, ...] = ()


@dataclass(frozen=True)
class Dataset:
    observations: tuple[Observation, ...]
    controls: tuple[str, ...]
    excluded: dict[str, int]
    source: str
    instruments: tuple[str, ...] = ()


def load_demand_csv(path: str | Path, controls: tuple[str, ...] = (), instruments: tuple[str, ...] = ()) -> Dataset:
    """Typed errors for an unreadable, non-UTF-8 or malformed file (never a bare OSError/UnicodeDecodeError)."""
    if set(controls) & set(instruments):
        raise ValidationError("a column cannot be both a control and an instrument")
    try:
        return _load_demand_csv(path, controls, instruments)
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise ValidationError(f"cannot read demand file {path}: {getattr(e, 'strerror', None) or e}") from e


def _load_demand_csv(path: str | Path, controls: tuple[str, ...] = (), instruments: tuple[str, ...] = ()) -> Dataset:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        cols = tuple(reader.fieldnames or ())
        for bad in FORBIDDEN_COLUMNS:
            if bad in cols:
                raise ValidationError(
                    f"column {bad!r} is ambiguous; this estimator takes only clean_price_per_100", field=bad
                )
        missing = [c for c in (*REQUIRED_COLUMNS, *controls, *instruments) if c not in cols]
        if missing:
            raise ValidationError(f"demand file missing columns: {missing}")
        obs: list[Observation] = []
        excluded: dict[str, int] = {}
        seen: set[str] = set()

        def skip(reason: str) -> None:
            excluded[reason] = excluded.get(reason, 0) + 1

        sources: set[str] = set()
        for row in reader:
            oid = (row["observation_id"] or "").strip()
            if not oid:
                skip("missing_observation_id")
                continue
            if oid in seen:
                raise ValidationError(f"duplicate observation_id {oid!r}", field="observation_id")
            seen.add(oid)
            try:
                ts = datetime.fromisoformat(row["observed_at"])
            except (TypeError, ValueError):
                skip("bad_timestamp")
                continue
            if ts.tzinfo is None:
                skip("timestamp_without_timezone")
                continue
            try:
                p, q = float(row["clean_price_per_100"]), float(row["quantity_demanded"])
                z = tuple(float(row[c]) for c in controls)
                iv = tuple(float(row[c]) for c in instruments)
            except (TypeError, ValueError):
                skip("non_numeric")
                continue
            if not all(math.isfinite(v) for v in (p, q, *z, *iv)):
                skip("non_finite")
                continue
            if p <= 0:
                skip("non_positive_price")
                continue
            if q <= 0:
                skip("non_positive_quantity")
                continue
            obs.append(Observation(oid, row["bond_id"], ts, p, q, z, iv))
            sources.add(row.get("source") or "unspecified")
    return Dataset(tuple(obs), controls, excluded, ",".join(sorted(sources)) or "unspecified", instruments)


@dataclass(frozen=True)
class ElasticityResult:
    elasticity: float
    standard_error: float
    ci_95: tuple[float, float]
    t_stat: float | None
    t_stat_reason: str | None
    df: int
    n_used: int
    n_excluded: dict[str, int]
    n_bonds: int
    r_squared: float
    condition_number: float
    max_leverage: float
    controls: tuple[str, ...]
    data_source: str
    price_range_by_bond: dict[str, tuple[float, float]]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": "log(Q) ~ bond fixed effects + log(clean_price_per_100)"
            + "".join(f" + {c}" for c in self.controls),
            "price_basis": "CLEAN_PER_100",
            "data_source": self.data_source,
            "n_used": self.n_used,
            "n_excluded": dict(self.n_excluded),
            "n_bonds": self.n_bonds,
            "elasticity": self.elasticity,
            "standard_error_hc3": self.standard_error,
            "ci_95": list(self.ci_95),
            "t_stat": self.t_stat,
            "t_stat_reason": self.t_stat_reason,
            "df": self.df,
            "r_squared": self.r_squared,
            "condition_number": self.condition_number,
            "max_leverage": self.max_leverage,
            "identification_assumption": IDENTIFICATION_ASSUMPTION,
            "warnings": list(self.warnings),
        }


def fit_elasticity(
    bond_ids: list[str],
    price: np.ndarray,
    quantity: np.ndarray,
    controls: np.ndarray | None = None,
    control_names: tuple[str, ...] = (),
    n_excluded: dict[str, int] | None = None,
    data_source: str = "unspecified",
) -> ElasticityResult:
    price = np.asarray(price, dtype=float)
    quantity = np.asarray(quantity, dtype=float)
    n = len(price)
    if n != len(quantity) or n != len(bond_ids):
        raise ValidationError("price, quantity and bond_ids must have the same length")
    if n == 0:
        raise IdentificationError("no usable observations")
    if not (
        np.all(np.isfinite(price)) and np.all(np.isfinite(quantity)) and np.all(price > 0) and np.all(quantity > 0)
    ):
        raise ValidationError("price and quantity must be finite and strictly positive")
    z = np.zeros((n, 0)) if controls is None else np.asarray(controls, dtype=float).reshape(n, -1)
    if z.shape[1] != len(control_names):
        raise ValidationError("control_names must match the control columns")

    names, codes, others = exog_design(bond_ids, z, control_names)
    logp, logq = np.log(price), np.log(quantity)
    X = np.column_stack([others, logp])  # price is the last column
    p = X.shape[1]
    if n - p < MIN_RESIDUAL_DF:
        raise IdentificationError(f"residual degrees of freedom {n - p} < {MIN_RESIDUAL_DF}")

    # price variation left after projecting on the other regressors (Frisch-Waugh)
    coef_o, *_ = np.linalg.lstsq(others, logp, rcond=None)
    resid_p = logp - others @ coef_o
    if float(np.mean(resid_p**2)) <= MIN_PRICE_VARIATION:
        raise IdentificationError("log price has no variation after controlling for bond effects and controls")
    if np.linalg.matrix_rank(X) < p:
        raise IdentificationError("design matrix is rank deficient")
    cond = float(np.linalg.cond(X / np.linalg.norm(X, axis=0)))
    if cond > MAX_CONDITION:
        raise IdentificationError(f"design matrix is ill-conditioned (condition number {cond:.3g})")

    Q, R = np.linalg.qr(X)
    beta_all = solve_triangular(R, Q.T @ logq)
    resid = logq - X @ beta_all
    h = np.sum(Q**2, axis=1)
    if float(h.max()) > MAX_LEVERAGE:
        raise IdentificationError(f"an observation has leverage {h.max():.6f} ~ 1; HC3 is undefined")
    w = (resid / (1.0 - h)) ** 2
    B = Q * np.sqrt(w)[:, None]
    meat = B.T @ B
    c1 = solve_triangular(R, meat)
    cov = solve_triangular(R, c1.T).T
    b = float(beta_all[-1])
    se = math.sqrt(max(float(cov[-1, -1]), 0.0))
    df = n - p
    tcrit = float(stats.t.ppf(0.975, df))
    ssr = float(resid @ resid)
    sst = float(np.sum((logq - logq.mean()) ** 2))
    r2 = 1.0 - ssr / sst if sst > 0 else 1.0
    if se > 0:
        t_stat: float | None = b / se
        reason = None
    else:
        t_stat, reason = None, "zero residual variance (standard error is 0)"
    ranges = {nm: (float(price[codes == i].min()), float(price[codes == i].max())) for i, nm in enumerate(names)}
    warnings: list[str] = ["beta is an association, not a proven causal elasticity (see identification_assumption)"]
    if len(names) == 1:
        warnings.append("single bond: no fixed effects estimated beyond the intercept")
    return ElasticityResult(
        b,
        se,
        (b - tcrit * se, b + tcrit * se),
        t_stat,
        reason,
        df,
        n,
        dict(n_excluded or {}),
        len(names),
        r2,
        cond,
        float(h.max()),
        control_names,
        data_source,
        ranges,
        tuple(warnings),
    )


def exog_design(
    bond_ids: list[str], z: np.ndarray, control_names: tuple[str, ...]
) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Exogenous part of the design shared by OLS and 2SLS: intercept, bond dummies (first bond is the base) and
    standardised controls. Rejects too many bonds and controls that are constant within every bond."""
    n = len(bond_ids)
    names = sorted(set(bond_ids))
    if len(names) > MAX_BONDS:
        raise IdentificationError(f"dense fixed-effects design limited to {MAX_BONDS} bonds, got {len(names)}")
    index = {b: i for i, b in enumerate(names)}
    codes = np.array([index[b] for b in bond_ids])

    # time-invariant (within-bond constant) controls are collinear with the fixed effects
    for j, name in enumerate(control_names):
        col = z[:, j]
        within = col - np.array([col[codes == c].mean() for c in range(len(names))])[codes]
        if np.max(np.abs(within)) <= 1e-12 * max(1.0, float(np.max(np.abs(col)))):
            raise IdentificationError(
                f"control {name!r} is constant within every bond and collinear with the fixed effects", field=name
            )
    zc = z - z.mean(axis=0) if z.shape[1] else z
    sd = zc.std(axis=0) if z.shape[1] else np.array([])
    zs = zc / np.where(sd > 0, sd, 1.0) if z.shape[1] else zc
    dummies = np.zeros((n, len(names) - 1))
    for c in range(1, len(names)):
        dummies[codes == c, c - 1] = 1.0
    return names, codes, np.column_stack([np.ones(n), dummies, zs])


def fit_dataset(ds: Dataset) -> ElasticityResult:
    obs = ds.observations
    z = np.array([o.controls for o in obs], dtype=float) if ds.controls else None
    return fit_elasticity(
        [o.bond_id for o in obs],
        np.array([o.price for o in obs]),
        np.array([o.quantity for o in obs]),
        z,
        ds.controls,
        ds.excluded,
        ds.source,
    )


def price_range_warning(res: ElasticityResult, bond_id: str, price_per_100: float) -> str | None:
    """Return a warning when a scenario price is outside the bond's fitted quote range."""
    bounds = res.price_range_by_bond.get(bond_id)
    if bounds is None:
        return "bond not in the fitted sample"
    low, high = bounds
    if not low <= price_per_100 <= high:
        return f"extrapolation: price outside observed range [{low:.4f}, {high:.4f}]"
    return None


def demand_scenarios(
    res: ElasticityResult,
    bond_id: str,
    reference_price: float,
    pct_changes: tuple[float, ...] = (-0.02, -0.01, 0.01, 0.02),
) -> list[dict[str, Any]]:
    """Finite price moves: Q_new/Q_old = (P_new/P_old)^beta. Flags prices outside the bond's observed range."""
    out = []
    for d in pct_changes:
        new_p = reference_price * (1 + d)
        row: dict[str, Any] = {
            "bond_id": bond_id,
            "price_change_pct": 100 * d,
            "new_price_per_100": new_p,
            "demand_ratio": (1 + d) ** res.elasticity,
            "demand_change_pct": 100 * ((1 + d) ** res.elasticity - 1),
        }
        ends = sorted((1 + d) ** b for b in res.ci_95)  # sorted: the order flips when the price falls (ln r < 0)
        row["demand_ratio_ci_95"] = ends
        row["demand_change_pct_ci_95"] = [100 * (e - 1) for e in ends]
        if warning := price_range_warning(res, bond_id, new_p):
            row["warning"] = warning
        out.append(row)
    return out
