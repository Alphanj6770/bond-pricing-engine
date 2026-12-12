"""Instrumental-variables (2SLS) price elasticity of demand, with the diagnostics a reviewer will ask for.

    structural:   log Q_i = alpha_bond + beta * log P_i + theta' w_i + eps_i       (log P may be endogenous)
    first stage:  log P_i = a_bond     + pi' z_i      + phi' w_i   + v_i         (z = excluded instruments)

OLS is biased when an unobserved demand shock moves both price and quantity (the repository's Monte Carlo shows
coverage collapsing to ~0.70 at n=1000). With an instrument that shifts price but not demand (a cost or supply
shifter, randomised quote changes), 2SLS is consistent. It is only as good as the instrument, so the report carries:

* first-stage strength: heteroskedasticity-robust Wald F on the excluded instruments and partial R^2. F < 10 is the
  usual weak-instrument warning (Staiger-Stock); the estimate is then biased towards OLS and the interval unreliable.
* endogeneity: robust Durbin-Wu-Hausman control-function test (t-test on the first-stage residual added to OLS).
* over-identification: Sargan statistic when there are more instruments than endogenous regressors.

Exclusion (the instrument affects demand only through price) is an assumption no statistic can verify; it is
stated in the output. Standard errors are HC1 sandwich (HC3 leverage corrections are not standard for 2SLS).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats

from bondforge.demand.elasticity import MAX_CONDITION, MIN_RESIDUAL_DF, Dataset, exog_design, fit_elasticity
from bondforge.errors import IdentificationError, ValidationError

WEAK_F = 10.0
IV_ASSUMPTION = (
    "beta is a causal demand elasticity only if every instrument (i) moves the clean price (relevance: see the "
    "first-stage F) and (ii) affects quantity only through price (exclusion: an untestable assumption about the data). "
    "HC1-robust errors assume independence across observations."
)


@dataclass(frozen=True)
class IVResult:
    elasticity: float
    standard_error: float
    ci_95: tuple[float, float]
    df: int
    n_used: int
    n_bonds: int
    instruments: tuple[str, ...]
    controls: tuple[str, ...]
    first_stage_f: float
    first_stage_f_nonrobust: float
    first_stage_partial_r2: float
    weak_instrument: bool
    endogeneity_t: float
    endogeneity_p: float
    sargan: float | None
    sargan_p: float | None
    ols_elasticity: float
    ols_standard_error: float
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": "2SLS: log(Q) ~ bond FE + log(clean_price_per_100)"
            + "".join(f" + {c}" for c in self.controls)
            + f"; instruments: {', '.join(self.instruments)}",
            "estimator": "iv_2sls",
            "elasticity": self.elasticity,
            "standard_error_hc1": self.standard_error,
            "ci_95": list(self.ci_95),
            "df": self.df,
            "n_used": self.n_used,
            "n_bonds": self.n_bonds,
            "first_stage": {
                "robust_f": self.first_stage_f,
                "nonrobust_f": self.first_stage_f_nonrobust,
                "partial_r2": self.first_stage_partial_r2,
                "weak_instrument": self.weak_instrument,
                "rule_of_thumb": f"F < {WEAK_F:g} => weak instrument",
            },
            "endogeneity_test": {
                "method": "robust Durbin-Wu-Hausman (control function)",
                "t_stat": self.endogeneity_t,
                "p_value": self.endogeneity_p,
                "reading": "small p => OLS and 2SLS differ significantly: price looks endogenous, prefer 2SLS",
            },
            "overidentification": None
            if self.sargan is None
            else {"sargan": self.sargan, "p_value": self.sargan_p, "df": len(self.instruments) - 1},
            "ols_for_comparison": {"elasticity": self.ols_elasticity, "standard_error_hc3": self.ols_standard_error},
            "identification_assumption": IV_ASSUMPTION,
            "warnings": list(self.warnings),
        }


def _resid(a: np.ndarray, y: np.ndarray) -> np.ndarray:
    coef, *_ = np.linalg.lstsq(a, y, rcond=None)
    return np.asarray(y - a @ coef)


def _hc1(xh: np.ndarray, u: np.ndarray) -> np.ndarray:
    n, p = xh.shape
    bread = np.linalg.inv(xh.T @ xh)
    meat = (xh * (u**2)[:, None]).T @ xh
    return np.asarray(bread @ meat @ bread * (n / (n - p)))


def fit_elasticity_iv(
    bond_ids: list[str],
    price: np.ndarray,
    quantity: np.ndarray,
    instruments: np.ndarray,
    instrument_names: tuple[str, ...],
    controls: np.ndarray | None = None,
    control_names: tuple[str, ...] = (),
) -> IVResult:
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
    zi = np.asarray(instruments, dtype=float).reshape(n, -1)
    q = zi.shape[1]
    if q == 0 or q != len(instrument_names):
        raise ValidationError("at least one instrument is required and instrument_names must match its columns")
    if not np.all(np.isfinite(zi)):
        raise ValidationError("instruments must be finite")
    if set(instrument_names) & set(control_names):
        raise ValidationError("a column cannot be both an instrument and a control")
    w = np.zeros((n, 0)) if controls is None else np.asarray(controls, dtype=float).reshape(n, -1)
    if w.shape[1] != len(control_names):
        raise ValidationError("control_names must match the control columns")

    names, _codes, W = exog_design(bond_ids, w, control_names)
    k = W.shape[1]
    p = k + 1
    if n - (k + q) < MIN_RESIDUAL_DF or n - p < MIN_RESIDUAL_DF:
        raise IdentificationError(f"residual degrees of freedom {n - (k + q)} < {MIN_RESIDUAL_DF}")
    zs = (zi - zi.mean(axis=0)) / np.where(zi.std(axis=0) > 0, zi.std(axis=0), 1.0)
    Z = np.column_stack([W, zs])
    if np.linalg.matrix_rank(Z) < Z.shape[1]:
        raise IdentificationError("instrument matrix is rank deficient (an instrument is constant within bonds?)")
    cond = float(np.linalg.cond(Z / np.linalg.norm(Z, axis=0)))
    if cond > MAX_CONDITION:
        raise IdentificationError(f"instrument matrix is ill-conditioned (condition number {cond:.3g})")
    logp, logq = np.log(price), np.log(quantity)

    # ---- first stage: partial out W (Frisch-Waugh), then regress price on the excluded instruments
    xt = _resid(W, logp)
    Zt = np.column_stack([_resid(W, zs[:, j]) for j in range(q)])
    pi, *_ = np.linalg.lstsq(Zt, xt, rcond=None)
    v = xt - Zt @ pi
    ssr_u, ssr_r = float(v @ v), float(xt @ xt)
    if ssr_r <= 1e-24 * max(1.0, float(logp @ logp)):
        raise IdentificationError("log price has no variation after bond effects and controls")
    df_fs = n - k - q
    f_nonrobust = ((ssr_r - ssr_u) / q) / (ssr_u / df_fs) if ssr_u > 0 else math.inf
    V = _hc1(Zt, v) * (n - q) / df_fs  # small-sample scale on the full first-stage dimension
    try:
        f_robust = float(pi @ np.linalg.solve(V, pi)) / q
    except np.linalg.LinAlgError:
        f_robust = math.inf
    partial_r2 = 1.0 - ssr_u / ssr_r
    if partial_r2 <= 1e-12:
        raise IdentificationError("the instruments do not move the price at all (first-stage partial R^2 = 0)")

    # ---- second stage
    x_hat = logp - v  # = P_Z log P (W is inside Z, so the projection keeps the W part of log P)
    X = np.column_stack([W, logp])
    Xh = np.column_stack([W, x_hat])
    beta_all = np.linalg.solve(Xh.T @ X, Xh.T @ logq)
    u = logq - X @ beta_all  # structural residual uses the ACTUAL price
    cov = _hc1(Xh, u)
    b = float(beta_all[-1])
    se = math.sqrt(max(float(cov[-1, -1]), 0.0))
    df = n - p
    tcrit = float(stats.t.ppf(0.975, df))

    # ---- Durbin-Wu-Hausman (control function): add the first-stage residual to the structural OLS
    Xc = np.column_stack([W, logp, v])
    cf, *_ = np.linalg.lstsq(Xc, logq, rcond=None)
    ec = logq - Xc @ cf
    cov_c = _hc1(Xc, ec)
    se_v = math.sqrt(max(float(cov_c[-1, -1]), 0.0))
    t_dwh = float(cf[-1]) / se_v if se_v > 0 else math.inf
    p_dwh = float(2 * stats.t.sf(abs(t_dwh), n - Xc.shape[1]))

    sargan = sargan_p = None
    if q > 1:
        e = _resid(Z, u)
        r2 = 1.0 - float(e @ e) / float((u - u.mean()) @ (u - u.mean()))
        sargan = n * r2
        sargan_p = float(stats.chi2.sf(sargan, q - 1))

    ols = fit_elasticity(bond_ids, price, quantity, None if not control_names else w, control_names)
    weak = f_robust < WEAK_F
    warnings = []
    if weak:
        warnings.append(
            f"weak instrument: robust first-stage F = {f_robust:.2f} < {WEAK_F:g}; 2SLS is biased towards OLS and its "
            "interval is unreliable"
        )
    if sargan_p is not None and sargan_p < 0.05:
        warnings.append(
            f"over-identification rejected (Sargan p = {sargan_p:.3g}): at least one instrument looks invalid"
        )
    return IVResult(
        b,
        se,
        (b - tcrit * se, b + tcrit * se),
        df,
        n,
        len(names),
        instrument_names,
        control_names,
        f_robust,
        float(f_nonrobust),
        partial_r2,
        weak,
        t_dwh,
        p_dwh,
        sargan,
        sargan_p,
        ols.elasticity,
        ols.standard_error,
        tuple(warnings),
    )


def fit_dataset_iv(ds: Dataset) -> IVResult:
    if not ds.instruments:
        raise ValidationError("the dataset was loaded without instrument columns")
    obs = ds.observations
    return fit_elasticity_iv(
        [o.bond_id for o in obs],
        np.array([o.price for o in obs]),
        np.array([o.quantity for o in obs]),
        np.array([o.instruments for o in obs], dtype=float),
        ds.instruments,
        np.array([o.controls for o in obs], dtype=float) if ds.controls else None,
        ds.controls,
    )
