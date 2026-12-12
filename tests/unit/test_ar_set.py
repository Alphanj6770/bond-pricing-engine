"""Anderson-Rubin set: exact for one instrument, analytic tails + expansion for several (reviewer item: the old fixed grid
guessed the tails and called 'nothing on the grid' an empty set)."""

import math

import numpy as np
import pytest
from scipy import stats
from test_iv_hardening import make

from bondforge.demand import iv
from bondforge.demand.iv import _quadratic_set, fit_elasticity_iv


def ar_stat(a, b0, groups=None):
    """Independent re-computation of the AR statistic at b0 on partialled data (dense, no shared code with _ar_set)."""
    bonds, p, q, z, zn, c, cn = a
    codes = np.array([int(x[1:]) for x in bonds])
    nb = codes.max() + 1
    w = np.column_stack([np.eye(nb)[codes], (c - c.mean()) / c.std()])
    m = np.eye(len(p)) - w @ np.linalg.pinv(w)
    zt = m @ ((z - z.mean(axis=0)) / z.std(axis=0))
    e = m @ np.log(q) - b0 * (m @ np.log(p))
    n, k = zt.shape
    g = np.linalg.lstsq(zt, e, rcond=None)[0]
    u = e - zt @ g
    bread = np.linalg.inv(zt.T @ zt)
    meat = (zt * u[:, None]).T @ (zt * u[:, None])
    cov = bread @ meat @ bread * (n / (n - k))
    return float(g @ np.linalg.solve(cov, g))


def inside(intervals, t):
    return any(lo <= t <= hi for lo, hi in intervals)


@pytest.mark.parametrize(
    "coeffs,status,flag,expect",
    [
        ((1.0, 0.0, -4.0), "bounded", "no", ((-2.0, 2.0),)),  # t^2 < 4
        ((-1.0, 0.0, 4.0), "unbounded", "both", ((-math.inf, -2.0), (2.0, math.inf))),  # -t^2 + 4 < 0
        ((1.0, 0.0, 1.0), "empty", "empty", ()),  # t^2 + 1 < 0 never
        ((-1.0, 0.0, -1.0), "whole_line", "both", ((-math.inf, math.inf),)),
        ((0.0, 2.0, -4.0), "unbounded", "lower", ((-math.inf, 2.0),)),  # 2t - 4 < 0
        ((0.0, -2.0, 4.0), "unbounded", "upper", ((2.0, math.inf),)),
        ((0.0, 0.0, -1.0), "whole_line", "both", ((-math.inf, math.inf),)),
        ((0.0, 0.0, 1.0), "empty", "empty", ()),
    ],
)
def test_quadratic_inequality_cases(coeffs, status, flag, expect):
    ivs, st, fl = _quadratic_set(*coeffs)
    assert (st, fl) == (status, flag)
    assert len(ivs) == len(expect) and all(
        a == pytest.approx(b) and c == pytest.approx(d) for (a, c), (b, d) in zip(ivs, expect, strict=True)
    )


def test_one_instrument_set_is_exact_matches_a_dense_independent_scan_and_never_empty():
    for seed, strength in ((1, 3.0), (2, 1.0), (3, 0.15), (4, 0.03)):
        a = make(seed=seed, instr_strength=strength)
        r = fit_elasticity_iv(*a[:5], a[5], a[6])
        assert r.ar_exact is True and r.ar_status != "empty"
        crit = stats.chi2.ppf(0.95, 1)
        assert inside(r.ar_set, r.elasticity)  # the 2SLS estimate has AR = 0: always in the set
        for t in np.concatenate([np.linspace(-60, 60, 241), [-1e6, 1e6, -1e12, 1e12]]):
            assert (ar_stat(a, float(t)) < crit) == inside(r.ar_set, float(t)), (seed, t)


def test_a_weak_instrument_gives_a_set_that_is_the_complement_of_an_interval_including_both_infinities():
    a = make(n_bonds=12, per=10, seed=8, instr_strength=0.02)
    r = fit_elasticity_iv(*a[:5], a[5], a[6])
    assert r.weak_instrument and r.ar_status in ("unbounded", "whole_line") and r.ar_unbounded == "both"
    d = r.to_dict()["weak_iv_robust"]
    assert d["exact"] is True and d["method"].startswith("exact")


def test_several_instruments_tails_come_from_the_first_stage_statistic_not_from_a_grid_edge():
    weak = make(n_bonds=12, per=10, seed=8, instr_strength=0.02, n_instr=2)
    r = fit_elasticity_iv(*weak[:5], weak[5], weak[6])
    assert r.ar_exact is False and r.ar_unbounded in ("both", "lower", "upper")
    crit = stats.chi2.ppf(0.95, 2)
    # far points are judged by the real statistic, far beyond any grid: membership must agree
    for t in (-1e9, -1e5, 1e5, 1e9):
        assert (ar_stat(weak, t) < crit) == inside(r.ar_set, t), t
    for lo, hi in r.ar_set:  # every finite endpoint is a true crossing
        for e in (lo, hi):
            if math.isfinite(e):
                assert ar_stat(weak, e) == pytest.approx(crit, rel=1e-5)
    strong = make(seed=7, instr_strength=3.0, n_instr=2)
    s = fit_elasticity_iv(*strong[:5], strong[5], strong[6])
    assert s.ar_unbounded == "no" and s.ar_status == "bounded" and len(s.ar_set) == 1
    assert not inside(s.ar_set, 1e9) and not inside(s.ar_set, -1e9)


def test_no_accepted_point_with_several_instruments_is_not_called_empty():
    """A grossly invalid second instrument makes the model rejected everywhere; the numerical search must say it found
    nothing, not that the set is provably empty."""
    bonds, p, q, z, zn, c, cn = make(seed=12, n_instr=2)
    z_bad = z.copy()
    z_bad[:, 1] = np.log(q) + 0.01 * np.random.default_rng(1).standard_normal(len(q))
    r = fit_elasticity_iv(bonds, p, q, z_bad, zn, c, cn)
    assert r.ar_exact is False
    assert r.ar_set == () and r.ar_status == "none_found_on_grid" and r.ar_unbounded == "none_found"
    assert any("not a proof" in w for w in r.warnings)
    assert r.hansen_j_p < 1e-6  # the over-identification test agrees that the model is rejected
    d = r.to_dict()["weak_iv_robust"]
    assert d["exact"] is False and "not a proof" in d["reading"]


def test_cluster_robust_set_uses_the_same_exact_machinery():
    a = make(seed=14)
    r = fit_elasticity_iv(*a[:5], a[5], a[6], clusters=list(a[0]))
    assert r.ar_exact and inside(r.ar_set, r.elasticity)


def test_grid_constant_is_a_search_resolution_not_a_span():
    assert iv.AR_GRID >= 1001 and not hasattr(iv, "AR_SPAN_SE")
