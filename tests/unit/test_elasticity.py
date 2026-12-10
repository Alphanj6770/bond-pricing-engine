import csv
import math

import numpy as np
import pytest

from bondforge.demand import synth
from bondforge.demand.elasticity import demand_scenarios, fit_dataset, fit_elasticity, load_demand_csv
from bondforge.errors import IdentificationError, ValidationError

REFS = {"A": 99.0, "B": 101.5, "C": 97.2}


def _fit(data, controls=True):
    z = np.column_stack([data.market_rate, data.liquidity_score]) if controls else None
    return fit_elasticity(
        data.bond_ids, data.price, data.quantity, z, ("market_rate", "liquidity_score") if controls else ()
    )


@pytest.mark.parametrize("beta", [-0.5, -1.5, -3.0])
def test_i22_noiseless_design_recovers_beta(beta):
    r = _fit(synth.generate(1, REFS, 60, beta, noiseless=True))
    assert r.elasticity == pytest.approx(beta, abs=1e-8)
    assert r.standard_error < 1e-8
    assert r.r_squared == pytest.approx(1.0, abs=1e-12)


def test_noisy_exogenous_estimate_is_close_and_ci_covers():
    r = _fit(synth.generate(7, REFS, 300, -1.5))
    # fixed seed => deterministic; interval calibration over many seeds is the Monte Carlo study's job
    assert r.ci_95[0] < -1.5 < r.ci_95[1]
    assert r.df == 900 - (1 + 2 + 2 + 1) and r.n_bonds == 3


def test_hc3_matches_independent_formula_on_a_small_fixture():
    rng = np.random.default_rng(3)
    n = 40
    price = 100 * np.exp(0.05 * rng.standard_normal(n))
    q = np.exp(3 - 2 * np.log(price / 100) + 0.2 * rng.standard_normal(n))
    r = fit_elasticity(["A"] * n, price, q)
    X = np.column_stack([np.ones(n), np.log(price)])
    y = np.log(q)
    XtXi = np.linalg.inv(X.T @ X)  # fine here: tiny, well-conditioned; the engine itself never inverts
    e = y - X @ (XtXi @ X.T @ y)
    h = np.einsum("ij,jk,ik->i", X, XtXi, X)
    meat = (X * (e**2 / (1 - h) ** 2)[:, None]).T @ X
    se = math.sqrt((XtXi @ meat @ XtXi)[1, 1])
    assert r.standard_error == pytest.approx(se, rel=1e-9)


def test_endogenous_prices_bias_beta_and_ci_undercovers():
    # a property of the estimator over many datasets, not of one lucky/unlucky draw
    fits = [
        _fit(synth.generate(500 + k, REFS, 333, -1.5, sigma_p=0.03, sigma_q=0.2, dgp="endogenous")) for k in range(60)
    ]
    mean_bias = sum(f.elasticity + 1.5 for f in fits) / len(fits)
    coverage = sum(f.ci_95[0] <= -1.5 <= f.ci_95[1] for f in fits) / len(fits)
    assert mean_bias > 0.2  # biased towards zero (less elastic than the truth)
    assert coverage < 0.85  # and the nominal 95% interval does not cover the truth


def test_exogenous_design_is_roughly_calibrated():
    fits = [_fit(synth.generate(900 + k, REFS, 333, -1.5, sigma_p=0.03, sigma_q=0.2)) for k in range(60)]
    assert abs(sum(f.elasticity + 1.5 for f in fits) / len(fits)) < 0.1
    assert sum(f.ci_95[0] <= -1.5 <= f.ci_95[1] for f in fits) / len(fits) > 0.85


def test_constant_price_is_rejected():
    n = 30
    with pytest.raises(IdentificationError):
        fit_elasticity(["A"] * n, np.full(n, 99.0), np.exp(np.random.default_rng(0).normal(size=n)))


def test_no_within_bond_variation_is_rejected():
    ids = ["A"] * 15 + ["B"] * 15
    price = np.array([99.0] * 15 + [101.0] * 15)  # varies across bonds only
    with pytest.raises(IdentificationError):
        fit_elasticity(ids, price, np.exp(np.random.default_rng(0).normal(size=30)))


def test_collinear_and_time_invariant_controls_are_rejected():
    d = synth.generate(2, REFS, 40, -1.0)
    ids, p, q = d.bond_ids, d.price, d.quantity
    z_dup = np.column_stack([d.market_rate, 2 * d.market_rate])
    with pytest.raises(IdentificationError):
        fit_elasticity(ids, p, q, z_dup, ("a", "b"))
    z_const = np.array([[{"A": 1.0, "B": 2.0, "C": 3.0}[b]] for b in ids])  # constant within each bond
    with pytest.raises(IdentificationError, match="constant within every bond"):
        fit_elasticity(ids, p, q, z_const, ("credit_score",))


def test_too_few_observations_and_bad_values():
    with pytest.raises(IdentificationError):
        fit_elasticity(["A"] * 5, np.array([99, 100, 101, 98, 102.0]), np.array([1, 2, 3, 4, 5.0]))
    with pytest.raises(ValidationError):
        fit_elasticity(["A"] * 20, np.full(20, -1.0), np.ones(20))
    with pytest.raises(IdentificationError):
        fit_elasticity([f"B{i}" for i in range(501)], np.ones(501), np.ones(501))


def test_csv_loading_exclusions_and_forbidden_columns(tmp_path):
    d = synth.generate(5, REFS, 20, -1.0)
    path = tmp_path / "d.csv"
    synth.write_csv(path, d)
    rows = list(csv.DictReader(open(path)))
    rows[0]["quantity_demanded"] = "0"
    rows[1]["clean_price_per_100"] = "-3"
    rows[2]["observed_at"] = "2026-12-01T10:00:00"  # no timezone
    rows[3]["market_rate"] = "nan"
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    ds = load_demand_csv(path, ("market_rate", "liquidity_score"))
    assert ds.excluded == {
        "non_positive_quantity": 1,
        "non_positive_price": 1,
        "timestamp_without_timezone": 1,
        "non_finite": 1,
    }
    assert len(ds.observations) == 56
    res = fit_dataset(ds)
    assert res.n_used == 56 and res.n_excluded["non_positive_price"] == 1
    # dirty/ambiguous price column rejected
    bad = tmp_path / "bad.csv"
    bad.write_text("observation_id,bond_id,observed_at,price_per_100,quantity_demanded\n")
    with pytest.raises(ValidationError, match="ambiguous"):
        load_demand_csv(bad)
    dup = tmp_path / "dup.csv"
    dup.write_text(
        "observation_id,bond_id,observed_at,clean_price_per_100,quantity_demanded\n"
        "x,A,2026-12-01T10:00:00+05:30,99,1\nx,A,2026-12-01T10:00:00+05:30,99,1\n"
    )
    with pytest.raises(ValidationError, match="duplicate"):
        load_demand_csv(dup)


def test_scenarios_flag_extrapolation():
    r = _fit(synth.generate(1, REFS, 60, -1.5, noiseless=True))
    out = demand_scenarios(r, "A", 99.0, (0.01, 0.5))
    assert out[0]["demand_ratio"] == pytest.approx(1.01**-1.5, rel=1e-6)
    assert "warning" not in out[0] and "extrapolation" in out[1]["warning"]
    assert "not in the fitted sample" in demand_scenarios(r, "Z", 99.0, (0.01,))[0]["warning"]


def test_output_is_finite_json_even_with_zero_se():
    import json

    r = _fit(synth.generate(1, REFS, 60, -1.5, noiseless=True))
    json.dumps(r.to_dict(), allow_nan=False)


def test_estimation_error_does_not_depend_on_the_true_beta_for_fixed_noise():
    # log Q is linear in beta * x with identical noise, so beta_hat - beta is invariant: a single true beta suffices in the MC
    errs = []
    for beta in (-0.5, -1.5, -3.0):
        r = _fit(synth.generate(21, REFS, 100, beta))
        errs.append(r.elasticity - beta)
    assert errs[0] == pytest.approx(errs[1], abs=1e-9) == pytest.approx(errs[2], abs=1e-9)
