"""2SLS elasticity: consistency where OLS is biased, diagnostics, and typed refusals."""

from __future__ import annotations

import json

import numpy as np
import pytest

from bondforge.cli import main
from bondforge.demand import synth
from bondforge.demand.elasticity import fit_elasticity, load_demand_csv
from bondforge.demand.iv import fit_dataset_iv, fit_elasticity_iv
from bondforge.demand.montecarlo import REFS
from bondforge.errors import IdentificationError, ValidationError

CTRL = ("market_rate", "liquidity_score")


def _fit(d, instruments=None, names=("cost_shifter",)):
    inst = d.cost_shifter[:, None] if instruments is None else instruments
    return fit_elasticity_iv(
        d.bond_ids, d.price, d.quantity, inst, names, np.column_stack([d.market_rate, d.liquidity_score]), CTRL
    )


def test_noiseless_data_recovers_beta_exactly():
    d = synth.generate(1, REFS, 60, -1.5, noiseless=True)
    # observed prices/quantities are rounded, so exact recovery is to ~1e-9; the platform (BLAS) moves the last digits
    assert _fit(d).elasticity == pytest.approx(-1.5, abs=1e-8)


def test_2sls_removes_the_endogeneity_bias_that_ols_has():
    """Average over seeds (a single draw is noisy): OLS is biased by ~+0.34, 2SLS is not."""
    ols, iv = [], []
    for seed in range(40):
        d = synth.generate(500 + seed, REFS, 1000, -1.5, dgp="endogenous", sigma_p=0.03, sigma_q=0.2)
        r = _fit(d)
        ols.append(r.ols_elasticity)
        iv.append(r.elasticity)
    assert np.mean(ols) + 1.5 > 0.25
    assert abs(np.mean(iv) + 1.5) < 0.1


def test_strong_endogeneity_is_detected_and_exogeneity_is_not_flagged():
    d = synth.generate(7, REFS, 1000, -1.5, dgp="endogenous", sigma_p=0.03, sigma_q=0.2, sigma_u=0.5)
    assert _fit(d).endogeneity_p < 1e-3
    d = synth.generate(7, REFS, 1000, -1.5, dgp="exogenous", sigma_p=0.03, sigma_q=0.2)
    r = _fit(d)
    assert r.endogeneity_p > 0.01 and not r.weak_instrument


def test_weak_instrument_is_flagged():
    d = synth.generate(3, REFS, 50, -1.5, sigma_p=0.03, sigma_q=0.2)
    noise = np.random.default_rng(0).standard_normal(len(d.price))
    r = _fit(d, (d.cost_shifter * 1e-3 + noise)[:, None])
    assert r.weak_instrument and r.first_stage_f < 10
    assert any("weak instrument" in w for w in r.warnings)


def test_overidentification_statistic_with_two_instruments():
    d = synth.generate(4, REFS, 250, -1.5, dgp="endogenous", sigma_p=0.03, sigma_q=0.2)
    rng = np.random.default_rng(1)
    two = np.column_stack([d.cost_shifter, d.cost_shifter + rng.standard_normal(len(d.price))])
    r = _fit(d, two, ("c1", "c2"))
    assert r.sargan is not None and 0 <= r.sargan_p <= 1
    # an invalid instrument (correlated with the demand error through quantity) should be rejected
    bad = np.column_stack([d.cost_shifter, np.log(d.quantity) + 0.1 * rng.standard_normal(len(d.price))])
    assert _fit(d, bad, ("c1", "bad")).sargan_p < 0.05


def test_ols_comparison_matches_ols_fit():
    d = synth.generate(5, REFS, 100, -1.5)
    r = _fit(d)
    o = fit_elasticity(d.bond_ids, d.price, d.quantity, np.column_stack([d.market_rate, d.liquidity_score]), CTRL)
    assert r.ols_elasticity == o.elasticity


@pytest.mark.parametrize(
    "mutate, exc",
    [
        (lambda d: d.cost_shifter[:, None] * 0 + 1.0, IdentificationError),  # constant instrument: collinear with FE
        (lambda d: np.zeros((len(d.price), 0)), ValidationError),  # no instrument
        (lambda d: np.full((len(d.price), 1), np.nan), ValidationError),
    ],
)
def test_typed_refusals(mutate, exc):
    d = synth.generate(6, REFS, 30, -1.5)
    with pytest.raises(exc):
        _fit(d, mutate(d), ("z",) if mutate(d).shape[1] else ())


def test_instrument_that_is_also_a_control_is_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load_demand_csv("sample_data/demand_endogenous.csv", ("cost_shifter",), ("cost_shifter",))


def test_too_few_observations():
    d = synth.generate(8, {"A": 100.0}, 12, -1.5)
    with pytest.raises(IdentificationError):
        _fit(d)


def test_dataset_round_trip_and_cli(tmp_path, capsys):
    ds = load_demand_csv("sample_data/demand_endogenous.csv", CTRL, ("cost_shifter",))
    r = fit_dataset_iv(ds)
    assert r.n_used == 1000 and r.instruments == ("cost_shifter",)
    out = tmp_path / "el.json"
    code = main(
        ["elasticity", "--input", "sample_data/demand_endogenous.csv", "--controls", ",".join(CTRL)]
        + ["--instruments", "cost_shifter", "--output", str(out)]
    )
    assert code == 0
    rep = json.loads(out.read_text())
    assert rep["iv_2sls"]["elasticity"] == pytest.approx(r.elasticity, rel=1e-15)
    assert rep["iv_2sls"]["first_stage"]["weak_instrument"] is False
    assert "2SLS beta" in capsys.readouterr().out


def test_cli_missing_instrument_column_exits_2(tmp_path):
    code = main(
        ["elasticity", "--input", "sample_data/demand.csv", "--instruments", "cost_shifter"]
        + ["--output", str(tmp_path / "x.json")]
    )
    assert code == 2


def test_synth_instrument_column_does_not_change_other_columns():
    a = synth.generate(42, REFS, 50, -1.5, dgp="endogenous", instrument_noise=0.0)
    b = synth.generate(42, REFS, 50, -1.5, dgp="endogenous", instrument_noise=5.0)
    assert np.array_equal(a.price, b.price) and np.array_equal(a.quantity, b.quantity)
    assert not np.array_equal(a.cost_shifter, b.cost_shifter)


def test_montecarlo_writes_ols_and_iv_evidence(tmp_path):
    from bondforge.demand.montecarlo import run_and_write

    cells = run_and_write(4, str(tmp_path))
    assert {c["design"] for c in cells} == {"exogenous", "heteroskedastic", "endogenous"}
    iv = json.loads((tmp_path / "montecarlo_iv.json").read_text())
    assert len(iv) == 4 and all(c["estimator"] == "iv_2sls" and c["n_ok"] == 4 for c in iv)
    assert "first-stage F" in (tmp_path / "montecarlo_iv.md").read_text()
