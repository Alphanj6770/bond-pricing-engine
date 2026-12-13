"""Instrumental-variables (2SLS) price elasticity of demand, with the diagnostics a reviewer will ask for.

    structural:   log Q_i = alpha_bond + beta * log P_i + theta' w_i + eps_i       (log P may be endogenous)
    first stage:  log P_i = a_bond     + pi' z_i      + phi' w_i   + v_i         (z = excluded instruments)

OLS is biased when an unobserved demand shock moves both price and quantity (the repository's Monte Carlo shows
coverage collapsing to ~0.70 at n=1000). With an instrument that shifts price but not demand (a cost or supply
shifter, randomised quote changes), 2SLS is consistent. It is only as good as the instrument, so the report carries:

* first-stage strength: heteroskedasticity-robust Wald F on the excluded instruments and partial R^2. F < 10 is the
  usual weak-instrument warning (Staiger-Stock); the estimate is then biased towards OLS and the interval unreliable.
* endogeneity: robust Durbin-Wu-Hausman control-function test (t-test on the first-stage residual added to OLS).
* over-identification (more instruments than endogenous regressors only): the Sargan statistic (assumes
  homoskedastic errors) and the heteroskedasticity-robust Hansen J statistic from two-step efficient GMM.
* weak-identification-robust inference: an Anderson-Rubin confidence set that stays valid when the instruments are
  weak. It can be unbounded or disconnected, and is reported that way instead of being forced into an interval.

Anything that cannot be computed (singular covariance, zero residual variance, a perfect first stage) is reported as
`null` with a reason. An undefined statistic is never read as strong identification or as p = 0.

Exclusion (the instrument affects demand only through price) is an assumption no statistic can verify; it is
stated in the output. Standard errors are HC1 (independent observations) unless clustering is requested; with
`clusters` the sandwich is cluster-robust and at least MIN_CLUSTERS clusters are required.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import optimize, stats
from scipy.linalg import solve_triangular

from bondforge.demand.elasticity import MAX_CONDITION, MIN_RESIDUAL_DF, Dataset, exog_design, fit_elasticity
from bondforge.errors import IdentificationError, NumericalError, ValidationError

WEAK_F = 10.0
MIN_CLUSTERS = 10  # cluster-robust inference needs many clusters; with fewer it is declined, not approximated
AR_GRID = 2001  # search points over the whole real line (several instruments only; one instrument is solved exactly)
IV_ASSUMPTION = (
    "beta is a causal demand elasticity only if every instrument (i) moves the clean price (relevance: see the "
    "first-stage F) and (ii) affects quantity only through price (exclusion: an untestable assumption about the data). "
    "Standard errors are HC1 (independent observations) unless clustering is requested."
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
    first_stage_f: float | None
    first_stage_f_nonrobust: float | None
    first_stage_partial_r2: float
    weak_instrument: bool | None
    endogeneity_t: float | None
    endogeneity_p: float | None
    sargan: float | None
    sargan_p: float | None
    ols_elasticity: float
    ols_standard_error: float
    warnings: tuple[str, ...]
    hansen_j: float | None = None
    hansen_j_p: float | None = None
    covariance: str = "HC1"
    n_clusters: int | None = None
    ar_set: tuple[tuple[float, float], ...] | None = None
    ar_unbounded: str | None = None
    unavailable: dict[str, str] = field(default_factory=dict)
    ar_status: str | None = None
    ar_method: str | None = None
    ar_exact: bool | None = None
    ar_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        overid: dict[str, Any] | None = None
        if len(self.instruments) > 1:
            overid = {
                "df": len(self.instruments) - 1,
                "sargan": self.sargan,
                "sargan_p_value": self.sargan_p,
                "sargan_assumption": "homoskedastic errors",
                "hansen_j": self.hansen_j,
                "hansen_j_p_value": self.hansen_j_p,
                "hansen_j_method": "two-step efficient GMM, "
                + ("cluster-robust" if self.n_clusters else "heteroskedasticity-robust"),
            }
        return {
            "model": "2SLS: log(Q) ~ bond FE + log(clean_price_per_100)"
            + "".join(f" + {c}" for c in self.controls)
            + f"; instruments: {', '.join(self.instruments)}",
            "estimator": "iv_2sls",
            "elasticity": self.elasticity,
            "standard_error_hc1": self.standard_error,
            "covariance": self.covariance,
            "n_clusters": self.n_clusters,
            "ci_95": list(self.ci_95),
            "df": self.df,
            "n_used": self.n_used,
            "n_bonds": self.n_bonds,
            "first_stage": {
                "robust_f": self.first_stage_f,
                "nonrobust_f": self.first_stage_f_nonrobust,
                "partial_r2": self.first_stage_partial_r2,
                "weak_instrument": self.weak_instrument,
                "rule_of_thumb": f"F < {WEAK_F:g} => weak instrument (a heuristic, not a universal cutoff)",
            },
            "endogeneity_test": {
                "method": "robust Durbin-Wu-Hausman (control function)",
                "t_stat": self.endogeneity_t,
                "p_value": self.endogeneity_p,
                "reading": "small p => OLS and 2SLS differ significantly: price looks endogenous, prefer 2SLS",
            },
            "overidentification": overid,
            "weak_iv_robust": {
                "test": "Anderson-Rubin test inversion (single endogenous regressor)",
                "confidence_set_95": (
                    None
                    if self.ar_set is None
                    else [[None if math.isinf(x) else x for x in i] for i in self.ar_set]
                ),
                "unbounded": self.ar_unbounded,
                "status": self.ar_status,
                "method": self.ar_method,
                "exact": self.ar_exact,
                "note": self.ar_note,
                "reading": "valid whatever the instrument strength; an unbounded or empty set is a finding, not an error. "
                "exact=false means a numerical search: 'none_found_on_grid' is not a proof of an empty set",
            },
            "unavailable": dict(self.unavailable),
            "ols_for_comparison": {"elasticity": self.ols_elasticity, "standard_error_hc3": self.ols_standard_error},
            "identification_assumption": IV_ASSUMPTION,
            "warnings": list(self.warnings),
        }


def _matrix(a: np.ndarray | None, n: int, names: tuple[str, ...], what: str) -> np.ndarray:
    """A 2-D float array with exactly n rows and one column per name. A 1-D array is one column; any other shape is
    refused rather than silently reshaped (a (2n, k/2) array would otherwise pass for n rows)."""
    if a is None:
        out = np.zeros((n, 0))
    else:
        out = np.asarray(a, dtype=float)
        if out.ndim == 1:
            out = out.reshape(-1, 1)
        if out.ndim != 2 or out.shape[0] != n:
            raise ValidationError(f"{what} must have shape ({n}, k); got {tuple(np.shape(a))}")
    if out.shape[1] != len(names):
        raise ValidationError(f"{what}: {out.shape[1]} columns but {len(names)} names")
    if len(set(names)) != len(names):
        raise ValidationError(f"{what} names must be distinct")
    if not np.all(np.isfinite(out)):
        raise ValidationError(f"{what} must be finite")
    return out


def _resid(a: np.ndarray, y: np.ndarray) -> np.ndarray:
    coef, *_ = np.linalg.lstsq(a, y, rcond=None)
    return np.asarray(y - a @ coef)


def _group_scores(x: np.ndarray, u: np.ndarray, groups: np.ndarray | None) -> np.ndarray:
    """Score contributions: one row per observation (independent data) or the sum within each cluster."""
    s = x * u[:, None]
    if groups is None:
        return np.asarray(s)
    _, inv = np.unique(groups, return_inverse=True)
    sg = np.zeros((int(inv.max()) + 1, x.shape[1]))
    np.add.at(sg, inv, s)
    return sg


def _scores_meat(x: np.ndarray, u: np.ndarray, groups: np.ndarray | None) -> np.ndarray:
    """sum_i u_i^2 x_i x_i' (independent observations) or sum_g (x_g'u_g)(x_g'u_g)' (clusters)."""
    sg = _group_scores(x, u, groups)
    return np.asarray(sg.T @ sg)


def _bread(x: np.ndarray) -> np.ndarray:
    """(X'X)^-1 from the QR factor: R^-1 R^-T. Avoids forming and inverting the normal equations."""
    _, r = np.linalg.qr(x)
    rinv = solve_triangular(r, np.eye(r.shape[0]))
    return np.asarray(rinv @ rinv.T)


def _sandwich(x: np.ndarray, u: np.ndarray, groups: np.ndarray | None) -> np.ndarray:
    """Bread * meat * bread with small-sample scaling: HC1 n/(n-p); cluster G/(G-1) (n-1)/(n-p)."""
    n, p = x.shape
    bread = _bread(x)
    cov = bread @ _scores_meat(x, u, groups) @ bread
    cov = (cov + cov.T) / 2
    if groups is None:
        scale = n / (n - p)
    else:
        g = len(np.unique(groups))
        scale = g / (g - 1) * (n - 1) / (n - p)
    return np.asarray(cov * scale)


def _se(var: float, scale: float, what: str) -> float:
    """sqrt of a variance. A tiny negative value is rounding noise; a materially negative one is a failure that
    must not be masked by max(var, 0)."""
    if not math.isfinite(var):
        raise NumericalError(f"{what} variance is not finite")
    if var < -1e-9 * max(scale, 1e-300):
        raise NumericalError(f"{what} variance is materially negative ({var:.3g}): covariance estimate is unreliable")
    return math.sqrt(max(var, 0.0))


def _wald(coef: np.ndarray, cov: np.ndarray) -> tuple[float | None, str | None]:
    """coef' cov^-1 coef, or (None, reason) when cov is singular/non-finite. Never infinity."""
    if not np.all(np.isfinite(cov)) or not np.all(np.isfinite(coef)):
        return None, "covariance matrix is not finite"
    if np.linalg.matrix_rank(cov) < cov.shape[0] or np.linalg.cond(cov) > 1e13:
        return None, "covariance matrix is singular (redundant or degenerate instruments)"
    return float(coef @ np.linalg.solve(cov, coef)), None


@dataclass(frozen=True)
class ARSet:
    """The Anderson-Rubin set {beta0 : robust AR statistic(beta0) < chi2_q(0.95)} and how trustworthy its shape is.

    status    bounded | unbounded | whole_line | empty | none_found_on_grid | undetermined
    exact     True when the set is the exact solution of a quadratic inequality (one instrument); False for the numerical
              search used with several instruments, where `status`/`note` say what was and was not established
    """

    intervals: tuple[tuple[float, float], ...] | None
    unbounded: str | None  # no | lower | upper | both | empty | none_found
    status: str
    method: str
    exact: bool
    note: str = ""


def _quadratic_set(a: float, b: float, c: float) -> tuple[tuple[tuple[float, float], ...], str, str]:
    """{t : a t^2 + b t + c < 0} as intervals, status and unbounded flag. Exact up to floating-point root accuracy."""
    scale = max(abs(a), abs(b), abs(c))
    if scale == 0.0:
        return (), "undetermined", "none_found"
    a, b, c = a / scale, b / scale, c / scale
    if abs(a) <= 1e-13:  # effectively linear
        if abs(b) <= 1e-13:
            return (((-math.inf, math.inf),), "whole_line", "both") if c < 0 else ((), "empty", "empty")
        r = -c / b
        return (((-math.inf, r),), "unbounded", "lower") if b > 0 else (((r, math.inf),), "unbounded", "upper")
    disc = b * b - 4 * a * c
    if disc <= 0:
        return (((-math.inf, math.inf),), "whole_line", "both") if a < 0 else ((), "empty", "empty")
    sq = math.sqrt(disc)
    q_ = -0.5 * (b + math.copysign(sq, b))  # stable root pair
    roots = sorted(r for r in (q_ / a, c / q_ if q_ != 0 else q_ / a) if math.isfinite(r))
    if len(roots) < 2:
        roots = sorted([(-b - sq) / (2 * a), (-b + sq) / (2 * a)])
    r1, r2 = roots
    if a > 0:
        return ((r1, r2),), "bounded", "no"
    return ((-math.inf, r1), (r2, math.inf)), "unbounded", "both"


def _ar_set(y: np.ndarray, x: np.ndarray, zt: np.ndarray, groups: np.ndarray | None, b: float, se: float) -> ARSet:
    """Anderson-Rubin confidence set for the single endogenous regressor. All variables are already partialled on the
    exogenous regressors.

    Under H0: beta = b0 the residual is LINEAR in b0, so the reduced-form coefficient is gy - b0 gx and its (cluster)
    covariance is the quadratic bread (Syy - b0 (Syx + Sxy) + b0^2 Sxx) bread, built once.
    * One instrument: AR(b0) < crit is a quadratic inequality in b0 (Fieller). It is solved EXACTLY: the set is a bounded
      interval, the complement of one (unbounded on both sides), the whole line, a half-line, or genuinely empty.
    * Several instruments: AR(+-infinity) equals the robust first-stage Wald statistic (the tails belong to the set iff it is
      below crit), which settles the unbounded ends analytically. The finite part is searched on a grid that covers the whole
      real line (b0 = b + se tan(theta)), crossings are refined by Brent, and a tail whose crossing lies beyond the grid is
      found by geometric expansion. This search can in principle miss two crossings inside one grid cell, so the result is
      labelled numerical, and "no accepted point found" is NOT reported as an empty set.
    """
    n, q = zt.shape
    crit = float(stats.chi2.ppf(0.95, q))
    bread = _bread(zt)
    gy, gx = bread @ (zt.T @ y), bread @ (zt.T @ x)
    sy, sx = _group_scores(zt, y - zt @ gy, groups), _group_scores(zt, x - zt @ gx, groups)
    syy, sxx, syx = sy.T @ sy, sx.T @ sx, sy.T @ sx
    scale = n / (n - q)
    if q == 1:
        k = float(bread[0, 0] ** 2) * scale
        aa = float(gx[0] ** 2 - crit * k * sxx[0, 0])
        bb = float(-2 * gx[0] * gy[0] + 2 * crit * k * syx[0, 0])
        cc = float(gy[0] ** 2 - crit * k * syy[0, 0])
        intervals, status, flag = _quadratic_set(aa, bb, cc)
        if status == "undetermined":
            return ARSet(None, None, "undetermined", "exact quadratic", True, "the reduced form is degenerate (0/0)")
        return ARSet(intervals, flag, status, "exact quadratic (Fieller)", True)

    def ar(b0: float) -> float:
        gam = gy - b0 * gx
        cov = bread @ (syy - b0 * (syx + syx.T) + b0 * b0 * sxx) @ bread * scale
        stat, _ = _wald(gam, (cov + cov.T) / 2)
        return math.inf if stat is None else stat

    w_inf, _why = _wald(gx, bread @ sxx @ bread * scale)  # AR(+-infinity): the robust first-stage Wald statistic
    tails_in: bool | None = None if w_inf is None else bool(w_inf < crit)
    step0 = max(se, 1e-8 * max(abs(b), 1.0))
    theta = np.linspace(-math.pi / 2, math.pi / 2, AR_GRID + 2)[1:-1]
    grid = b + step0 * np.tan(theta)
    vals = np.array([ar(float(g)) for g in grid])
    if np.all(np.isinf(vals)):
        return ARSet(
            None, None, "undetermined", "grid search", False, "the AR statistic is undefined (singular covariance)"
        )
    inside = vals < crit

    def cross(lo: float, hi: float) -> float:
        return float(optimize.brentq(lambda t: ar(t) - crit, lo, hi, xtol=1e-12))

    def expand(sign: int, edge: float) -> float | None:
        prev, dist = edge, abs(edge - b)
        for _ in range(60):  # out to ~1e18 times the distance of the grid edge
            dist *= 2
            t = b + sign * dist
            if ar(t) < crit:
                return cross(*(sorted((prev, t))))
            prev = t
        return None

    notes: list[str] = []
    ivs: list[tuple[float, float]] = []
    i = 0
    while i < len(grid):
        if not inside[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(grid) and inside[j + 1]:
            j += 1
        lo = cross(float(grid[i - 1]), float(grid[i])) if i > 0 else float(grid[0])
        hi = cross(float(grid[j]), float(grid[j + 1])) if j < len(grid) - 1 else float(grid[-1])
        ivs.append((lo, hi))
        i = j + 1
    if (
        tails_in
    ):  # the unbounded ends belong to the set; attach them to the first/last interval or find where they start
        if ivs and ivs[0][0] == float(grid[0]):
            ivs[0] = (-math.inf, ivs[0][1])
        else:
            r = expand(-1, float(grid[0]))
            if r is None:
                notes.append("the lower tail starts beyond the search range")
            ivs.insert(0, (-math.inf, r if r is not None else float(grid[0])))
        if ivs and ivs[-1][1] == float(grid[-1]):
            ivs[-1] = (ivs[-1][0], math.inf)
        else:
            r = expand(+1, float(grid[-1]))
            if r is None:
                notes.append("the upper tail starts beyond the search range")
            ivs.append((r if r is not None else float(grid[-1]), math.inf))
    elif tails_in is None:
        notes.append("the tail statistic is undefined, so unbounded ends were judged from the grid edges only")
    if not ivs:
        return ARSet(
            (),
            "none_found",
            "none_found_on_grid",
            "grid search",
            False,
            "no accepted point on the search grid and the tails are rejected; with several instruments this is not a proof "
            "that the set is empty",
        )
    lo_open, hi_open = math.isinf(ivs[0][0]), math.isinf(ivs[-1][1])
    flag = "both" if lo_open and hi_open else "lower" if lo_open else "upper" if hi_open else "no"
    status = (
        "bounded"
        if flag == "no" and len(ivs) == 1
        else "whole_line"
        if len(ivs) == 1 and flag == "both"
        else "unbounded"
        if flag != "no"
        else "disconnected"
    )
    return ARSet(
        tuple(ivs),
        flag,
        status,
        "numerical search (tail limit exact, finite part grid-refined)",
        False,
        "; ".join(notes),
    )


def fit_elasticity_iv(
    bond_ids: list[str],
    price: np.ndarray,
    quantity: np.ndarray,
    instruments: np.ndarray,
    instrument_names: tuple[str, ...],
    controls: np.ndarray | None = None,
    control_names: tuple[str, ...] = (),
    clusters: list[str] | None = None,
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
    if not instrument_names:
        raise ValidationError("at least one instrument is required")
    zi = _matrix(instruments, n, instrument_names, "instruments")
    q = zi.shape[1]
    if set(instrument_names) & set(control_names):
        raise ValidationError("a column cannot be both an instrument and a control")
    w = _matrix(controls, n, control_names, "controls")
    groups: np.ndarray | None = None
    n_clusters: int | None = None
    if clusters is not None:
        if len(clusters) != n:
            raise ValidationError(f"clusters must have one label per observation ({n}), got {len(clusters)}")
        groups = np.asarray(clusters)
        n_clusters = len(np.unique(groups))
        if n_clusters < MIN_CLUSTERS:
            raise IdentificationError(
                f"cluster-robust inference needs at least {MIN_CLUSTERS} clusters; got {n_clusters}"
            )

    names, _codes, W = exog_design(bond_ids, w, control_names)
    k = W.shape[1]
    p = k + 1
    if n - (k + q) < MIN_RESIDUAL_DF or n - p < MIN_RESIDUAL_DF:
        raise IdentificationError(f"residual degrees of freedom {n - (k + q)} < {MIN_RESIDUAL_DF}")
    zs = (zi - zi.mean(axis=0)) / np.where(zi.std(axis=0) > 0, zi.std(axis=0), 1.0)
    Z = np.column_stack([W, zs])
    if np.linalg.matrix_rank(Z) < Z.shape[1]:
        raise IdentificationError(
            "instrument matrix is rank deficient (an instrument is constant within bonds, or instruments are "
            "collinear with each other or with the controls)"
        )
    cond = float(np.linalg.cond(Z / np.linalg.norm(Z, axis=0)))
    if cond > MAX_CONDITION:
        raise IdentificationError(f"instrument matrix is ill-conditioned (condition number {cond:.3g})")
    logp, logq = np.log(price), np.log(quantity)
    unavailable: dict[str, str] = {}
    warnings: list[str] = []

    # ---- first stage: partial out W (Frisch-Waugh), then regress price on the excluded instruments
    xt = _resid(W, logp)
    yt = _resid(W, logq)
    Zt = np.column_stack([_resid(W, zs[:, j]) for j in range(q)])
    pi, *_ = np.linalg.lstsq(Zt, xt, rcond=None)
    v = xt - Zt @ pi
    ssr_u, ssr_r = float(v @ v), float(xt @ xt)
    if ssr_r <= 1e-24 * max(1.0, float(logp @ logp)):
        raise IdentificationError("log price has no variation after bond effects and controls")
    df_fs = n - k - q
    partial_r2 = 1.0 - ssr_u / ssr_r
    if partial_r2 <= 1e-12:
        raise IdentificationError("the instruments do not move the price at all (first-stage partial R^2 = 0)")
    perfect = ssr_u <= 1e-24 * ssr_r  # an exact first stage: F is undefined, not "huge"
    f_nonrobust: float | None = None
    f_robust: float | None = None
    weak: bool | None
    if perfect:
        weak = False
        unavailable["first_stage_f"] = (
            "first stage fits exactly (zero residual): F is undefined; instruments are strong"
        )
        warnings.append("first stage is exact (partial R^2 = 1): F statistics are undefined, not infinite")
    else:
        f_nonrobust = ((ssr_r - ssr_u) / q) / (ssr_u / df_fs)
        vfs = _sandwich(Zt, v, groups) * (n - q) / df_fs
        wald, why = _wald(pi, vfs)
        if wald is None:
            weak = None  # strength is unknown, never "strong"
            unavailable["first_stage_f"] = f"robust F unavailable: {why}"
            warnings.append(f"robust first-stage F unavailable ({why}); instrument strength is NOT established")
        else:
            f_robust = wald / q
            weak = f_robust < WEAK_F

    # ---- second stage
    x_hat = logp - v  # = P_Z log P (W is inside Z, so the projection keeps the W part of log P)
    X = np.column_stack([W, logp])
    Xh = np.column_stack([W, x_hat])
    beta_all = np.linalg.solve(Xh.T @ X, Xh.T @ logq)
    u = logq - X @ beta_all  # structural residual uses the ACTUAL price
    cov = _sandwich(Xh, u, groups)
    b = float(beta_all[-1])
    scale_b = float(np.var(logq)) / max(ssr_r, 1e-300)
    se = _se(float(cov[-1, -1]), scale_b, "2SLS")
    df = n - p
    tcrit = float(stats.t.ppf(0.975, df))
    if not (math.isfinite(b) and math.isfinite(se)):
        raise NumericalError("2SLS coefficient or standard error is not finite")
    if se == 0.0:
        warnings.append("structural residuals are zero: the standard error is 0 and inference is degenerate")

    # ---- Durbin-Wu-Hausman (control function): add the first-stage residual to the structural OLS
    t_dwh: float | None = None
    p_dwh: float | None = None
    if perfect:
        unavailable["endogeneity_test"] = "first-stage residual is identically zero: control function not identified"
    else:
        Xc = np.column_stack([W, logp, v])
        cf, *_ = np.linalg.lstsq(Xc, logq, rcond=None)
        ec = logq - Xc @ cf
        cov_c = _sandwich(Xc, ec, groups)
        se_v = _se(float(cov_c[-1, -1]), scale_b, "control-function")
        if se_v > 0:
            t_dwh = float(cf[-1]) / se_v
            p_dwh = float(2 * stats.t.sf(abs(t_dwh), n - Xc.shape[1]))
        else:
            unavailable["endogeneity_test"] = "zero residual variance in the control-function regression"

    # ---- over-identification
    sargan = sargan_p = hansen = hansen_p = None
    if q > 1:
        e = _resid(Z, u)
        sst_u = float((u - u.mean()) @ (u - u.mean()))
        if sst_u > 1e-24 * max(1.0, float(logq @ logq)):
            sargan = n * (1.0 - float(e @ e) / sst_u)
            sargan_p = float(stats.chi2.sf(max(sargan, 0.0), q - 1))
        else:
            unavailable["sargan"] = "structural residuals are identically zero: the statistic is 0/0"
        # Hansen J: two-step efficient GMM on the partialled-out variables (equivalent to W among the instruments)
        s_mat = _scores_meat(Zt, u, groups) / n
        if np.linalg.matrix_rank(s_mat) < q or np.linalg.cond(s_mat) > 1e13:
            unavailable["hansen_j"] = "moment covariance is singular: efficient GMM weight matrix does not exist"
        else:
            s_inv = np.linalg.inv(s_mat)
            xz = Zt.T @ xt / n
            denom = float(xz @ s_inv @ xz)
            if denom <= 0:
                unavailable["hansen_j"] = "degenerate first stage: GMM normal equations are singular"
            else:
                b_gmm = float(xz @ s_inv @ (Zt.T @ yt / n)) / denom
                g = Zt.T @ (yt - b_gmm * xt) / n
                hansen = float(n * g @ s_inv @ g)
                hansen_p = float(stats.chi2.sf(max(hansen, 0.0), q - 1))

    # ---- weak-identification-robust (Anderson-Rubin) confidence set
    ar = _ar_set(yt, xt, Zt, groups, b, se)
    ar_unb = ar.unbounded
    if ar.status == "undetermined":
        unavailable["anderson_rubin"] = ar.note

    ols = fit_elasticity(bond_ids, price, quantity, None if not control_names else w, control_names)
    if weak and f_robust is not None:
        warnings.append(
            f"weak instrument: robust first-stage F = {f_robust:.2f} < {WEAK_F:g}; 2SLS is biased towards OLS and its "
            "interval is unreliable (use the Anderson-Rubin set)"
        )
    if ar_unb in ("both", "lower", "upper"):
        warnings.append(f"Anderson-Rubin set is unbounded ({ar_unb}): the data do not bound the elasticity")
    if ar_unb == "empty":
        warnings.append(
            "Anderson-Rubin set is empty (exact): the model is rejected at every elasticity (check instruments)"
        )
    if ar_unb == "none_found":
        warnings.append(
            "no Anderson-Rubin accepted region was found by the numerical search (several instruments); this is not a "
            "proof that the set is empty"
        )
    for label, pv in (("Sargan", sargan_p), ("Hansen J", hansen_p)):
        if pv is not None and pv < 0.05:
            warnings.append(f"over-identification rejected ({label} p = {pv:.3g}): an instrument looks invalid")
    if n_clusters is None:
        warnings.append("independent observations assumed; serial or group dependence would make the errors too small")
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
        f_nonrobust,
        partial_r2,
        weak,
        t_dwh,
        p_dwh,
        sargan,
        sargan_p,
        ols.elasticity,
        ols.standard_error,
        tuple(warnings),
        hansen,
        hansen_p,
        "HC1" if groups is None else "cluster-robust (by bond)",
        n_clusters,
        ar.intervals,
        ar_unb,
        unavailable,
        ar.status,
        ar.method,
        ar.exact,
        ar.note,
    )


def fit_dataset_iv(ds: Dataset, cluster_by_bond: bool = False) -> IVResult:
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
        [o.bond_id for o in obs] if cluster_by_bond else None,
    )
