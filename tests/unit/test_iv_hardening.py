"""2SLS degeneracies, cluster-robust inference, Hansen J and the Anderson-Rubin set (end-phase E03/E14)."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from bondforge.demand.iv import MIN_CLUSTERS, fit_elasticity_iv
from bondforge.errors import IdentificationError, ValidationError


def make(n_bonds=20, per=30, beta=-1.5, seed=0, instr_strength=1.0, n_instr=1, endog=0.6, hetero=False):
    """Bond-level log-log demand with an endogenous price and `n_instr` valid instruments."""
    rng = np.random.default_rng(seed)
    n = n_bonds * per
    bonds = [f"B{i % n_bonds:02d}" for i in range(n)]
    z = rng.standard_normal((n, n_instr))
    demand_shock = rng.standard_normal(n)
    scale = (1 + np.abs(z[:, 0])) if hetero else 1.0
    logp = np.log(100) + 0.02 * (instr_strength * z.sum(axis=1) + endog * demand_shock + 0.5 * rng.standard_normal(n))
    logq = 3 + beta * (logp - np.log(100)) + 0.05 * demand_shock * scale
    ctrl = rng.standard_normal((n, 1))
    return bonds, np.exp(logp), np.exp(logq), z, tuple(f"z{j}" for j in range(n_instr)), ctrl, ("c",)


def fit(args, **kw):
    bonds, p, q, z, zn, c, cn = args
    return fit_elasticity_iv(bonds, p, q, z, zn, c, cn, **kw)


def test_matches_independent_closed_form_2sls():
    """Exactly identified 2SLS = (z~'y~)/(z~'x~) with everything partialled out of bond dummies and the control."""
    a = make(seed=3)
    bonds, p, q, z, zn, c, cn = a
    codes = np.array([int(b[1:]) for b in bonds])
    d = np.eye(20)[codes]
    cs = (c - c.mean()) / c.std()
    w = np.column_stack([d, cs])
    m = np.eye(len(p)) - w @ np.linalg.pinv(w)
    zt, xt, yt = m @ z[:, 0], m @ np.log(p), m @ np.log(q)
    assert fit(a).elasticity == pytest.approx(float(zt @ yt / (zt @ xt)), rel=1e-9)


def test_row_permutation_does_not_change_anything():
    a = make(seed=4, n_instr=2)
    r1 = fit(a)
    perm = np.random.default_rng(9).permutation(len(a[1]))
    b = ([a[0][i] for i in perm], a[1][perm], a[2][perm], a[3][perm], a[4], a[5][perm], a[6])
    r2 = fit(b)
    for f in ("elasticity", "standard_error", "first_stage_f", "endogeneity_p", "sargan", "hansen_j"):
        assert getattr(r2, f) == pytest.approx(getattr(r1, f), rel=1e-8, abs=1e-12), f


def test_misaligned_arrays_are_refused_not_reshaped():
    bonds, p, q, z, zn, c, cn = make(n_instr=2)
    with pytest.raises(ValidationError, match="shape"):
        fit_elasticity_iv(bonds, p, q, z.reshape(-1, 1)[: len(p)].reshape(len(p) // 2, 2), zn, c, cn)
    with pytest.raises(ValidationError, match="shape"):
        fit_elasticity_iv(bonds, p, q, np.vstack([z, z]), zn, c, cn)  # 2n rows
    with pytest.raises(ValidationError, match="shape"):
        fit_elasticity_iv(bonds, p, q, z, zn, np.vstack([c, c]), cn)
    with pytest.raises(ValidationError, match="distinct"):
        fit_elasticity_iv(bonds, p, q, z, ("a", "a"), c, cn)
    z_bad = z.copy()
    z_bad[0, 0] = np.nan
    with pytest.raises(ValidationError, match="finite"):
        fit_elasticity_iv(bonds, p, q, z_bad, zn, c, cn)
    c_bad = c.copy()
    c_bad[3, 0] = np.inf
    with pytest.raises(ValidationError, match="finite"):
        fit_elasticity_iv(bonds, p, q, z, zn, c_bad, cn)


def test_redundant_and_constant_instruments_are_rank_deficient():
    bonds, p, q, z, zn, c, cn = make(n_instr=1)
    with pytest.raises(IdentificationError, match="rank deficient"):
        fit_elasticity_iv(bonds, p, q, np.column_stack([z, 2 * z]), ("a", "b"), c, cn)
    with pytest.raises(IdentificationError, match="rank deficient"):  # no within-bond variation at all
        by_bond = np.array([[int(b[1:])] for b in bonds], dtype=float)
        fit_elasticity_iv(bonds, p, q, by_bond, ("by_bond",), c, cn)
    with pytest.raises(IdentificationError):  # instrument collinear with a control
        fit_elasticity_iv(bonds, p, q, c * 3 + 1, ("c2",), c, cn)


def test_perfect_first_stage_reports_unavailable_not_infinity():
    bonds, p, q, z, zn, c, cn = make(seed=5)
    # price is an exact function of the instrument within bond: first stage residual is (numerically) zero
    codes = np.array([int(b[1:]) for b in bonds])
    exact_p = np.exp(np.log(100) + 0.02 * z[:, 0] + 0.001 * codes)
    r = fit_elasticity_iv(bonds, exact_p, q, z, zn, c, cn)
    d = r.to_dict()
    assert r.first_stage_f is None and r.weak_instrument is False and "first_stage_f" in r.unavailable
    assert r.endogeneity_p is None and "endogeneity_test" in r.unavailable
    json.dumps(d, allow_nan=False)  # no NaN/Infinity anywhere


def test_zero_structural_residual_is_handled():
    bonds, p, _, z, zn, c, cn = make(seed=6)
    codes = np.array([int(b[1:]) for b in bonds])
    q_exact = np.exp(3 - 1.5 * (np.log(p) - np.log(100)) + 0.01 * codes)  # logq exactly linear in logp + bond effect
    r = fit_elasticity_iv(bonds, p, q_exact, z, zn, c, cn)
    assert r.elasticity == pytest.approx(-1.5, abs=1e-8)
    assert r.standard_error < 1e-8
    json.dumps(r.to_dict(), allow_nan=False)


def test_strong_instrument_has_bounded_ar_set_containing_truth():
    r = fit(make(seed=7, instr_strength=3.0))
    assert r.first_stage_f and r.first_stage_f > 50 and r.weak_instrument is False
    assert r.ar_unbounded == "no" and len(r.ar_set) == 1
    lo, hi = r.ar_set[0]
    assert lo < -1.5 < hi
    # with a strong instrument the AR set and the Wald interval nearly coincide
    assert lo == pytest.approx(r.ci_95[0], abs=0.15) and hi == pytest.approx(r.ci_95[1], abs=0.15)


def test_weak_instrument_gives_unbounded_ar_set_and_is_flagged():
    r = fit(make(n_bonds=12, per=10, seed=8, instr_strength=0.02))
    assert r.weak_instrument is True
    assert r.ar_unbounded in ("both", "lower", "upper")
    assert any("Anderson-Rubin set is unbounded" in w for w in r.warnings)
    assert r.ar_set and any(math.isinf(x) for iv in r.ar_set for x in iv)
    payload = r.to_dict()
    encoded = json.dumps(payload, allow_nan=False)
    out = json.loads(encoded)["weak_iv_robust"]
    assert out["confidence_set_95"] and any(x is None for iv in out["confidence_set_95"] for x in iv)


def test_ar_boundaries_sit_exactly_on_the_critical_value():
    """Every finite AR endpoint solves AR(beta0) = chi2(0.95): re-evaluate through the public estimator."""
    from scipy import stats

    a = make(seed=11, instr_strength=1.5)
    r = fit(a)
    lo, hi = r.ar_set[0]
    # reduced-form check by direct computation on partialled data
    bonds, p, q, z, zn, c, cn = a
    codes = np.array([int(b[1:]) for b in bonds])
    w = np.column_stack([np.eye(20)[codes], (c - c.mean()) / c.std()])
    m = np.eye(len(p)) - w @ np.linalg.pinv(w)
    zt, xt, yt = (m @ z[:, 0]).reshape(-1, 1), m @ np.log(p), m @ np.log(q)
    n = len(p)
    for b0 in (lo, hi):
        e = yt - b0 * xt
        g = np.linalg.lstsq(zt, e, rcond=None)[0]
        u = e - zt @ g
        bread = np.linalg.inv(zt.T @ zt)
        cov = bread @ ((zt * u[:, None]).T @ (zt * u[:, None])) @ bread * (n / (n - 1))
        assert float(g @ np.linalg.solve(cov, g)) == pytest.approx(stats.chi2.ppf(0.95, 1), rel=1e-6)


def test_hansen_j_is_robust_where_sargan_is_not():
    """Valid instruments + heteroskedasticity: J keeps its size (rare rejections); an invalid instrument is caught."""
    rej_j = 0
    trials = 60
    for s in range(trials):
        r = fit(make(n_bonds=10, per=30, seed=100 + s, n_instr=2, hetero=True))
        assert r.hansen_j is not None and r.hansen_j_p is not None and r.sargan_p is not None
        rej_j += r.hansen_j_p < 0.05
    assert rej_j / trials < 0.15
    bonds, p, q, z, zn, c, cn = make(seed=12, n_instr=2)
    z_bad = z.copy()
    z_bad[:, 1] = np.log(q) + 0.2 * np.random.default_rng(1).standard_normal(len(q))  # contaminated by the demand error
    bad = fit_elasticity_iv(bonds, p, q, z_bad, zn, c, cn)
    assert bad.hansen_j_p < 0.01 and bad.sargan_p < 0.01
    assert any("Hansen J" in w for w in bad.warnings)


def test_overidentification_absent_when_exactly_identified():
    r = fit(make(seed=13))
    assert r.hansen_j is None and r.sargan is None and r.to_dict()["overidentification"] is None


def test_cluster_robust_with_singleton_clusters_equals_hc1():
    a = make(seed=14)
    bonds = a[0]
    hc = fit(a)
    singles = fit(a, clusters=[f"obs{i}" for i in range(len(bonds))])
    assert singles.standard_error == pytest.approx(hc.standard_error, rel=1e-9)
    assert singles.covariance.startswith("cluster") and singles.n_clusters == len(bonds)


def test_cluster_by_bond_needs_enough_clusters():
    a = make(n_bonds=5, per=60, seed=15)
    with pytest.raises(IdentificationError, match=f"at least {MIN_CLUSTERS} clusters"):
        fit(a, clusters=list(a[0]))
    ok = fit(make(n_bonds=20, per=30, seed=15), clusters=list(make(n_bonds=20, per=30, seed=15)[0]))
    assert ok.n_clusters == 20 and math.isfinite(ok.standard_error)
    with pytest.raises(ValidationError, match="one label per observation"):
        fit(a, clusters=["x"])


def test_cluster_standard_errors_are_larger_under_group_shocks():
    """A demand shock shared inside each bond makes observations dependent: the cluster SE must exceed HC1."""
    bonds, p, q, z, zn, c, cn = make(n_bonds=30, per=20, seed=21)
    codes = np.array([int(b[1:]) for b in bonds])
    bond_shock = np.random.default_rng(5).standard_normal(30)[codes] * 0.05
    q2 = q * np.exp(bond_shock)  # the same shock hits every row of a bond
    hc = fit_elasticity_iv(bonds, p, q2, z, zn, c, cn)
    cl = fit_elasticity_iv(bonds, p, q2, z, zn, c, cn, clusters=list(bonds))
    assert cl.standard_error > hc.standard_error
