"""Small seeded Monte Carlo checks of the 2SLS inference claims (end-phase E14). They guard the DIRECTION and rough size
of each claim with generous bounds so they cannot flake; the full calibration tables are in results/montecarlo_iv.md."""

import numpy as np

from bondforge.demand.iv import fit_elasticity_iv

BETA = -1.5


def ar1(rng, n_bonds, per, rho, cols=1):
    """Stationary AR(1) series within each bond (rows are bond-major), unit variance."""
    x = np.empty((n_bonds, per, cols))
    x[:, 0] = rng.standard_normal((n_bonds, cols))
    for t in range(1, per):
        x[:, t] = rho * x[:, t - 1] + np.sqrt(1 - rho**2) * rng.standard_normal((n_bonds, cols))
    return x.reshape(n_bonds * per, cols)


def draw(seed, n_bonds, per, strength, rho=0.0, invalid=0.0, n_instr=1):
    rng = np.random.default_rng(seed)
    n = n_bonds * per
    ids = np.repeat(np.arange(n_bonds), per)
    z = ar1(rng, n_bonds, per, rho, n_instr)  # persistent instrument ...
    u = ar1(rng, n_bonds, per, rho)[:, 0]  # ... and persistent demand shock: serial correlation inside each bond
    group = 0.0
    logp = np.log(100) + 0.02 * (strength * z.sum(axis=1) + 0.8 * u + 0.4 * rng.standard_normal(n))
    logq = 3 + BETA * (logp - np.log(100)) + 0.05 * u + group + invalid * z[:, -1] * 0.05
    return [f"B{i:02d}" for i in ids], np.exp(logp), np.exp(logq), z, tuple(f"z{j}" for j in range(n_instr))


def covers(r):
    return r.ci_95[0] <= BETA <= r.ci_95[1]


def ar_covers(r):
    return r.ar_set is not None and any(lo <= BETA <= hi for lo, hi in r.ar_set)


def test_anderson_rubin_keeps_coverage_when_the_instrument_is_weak_and_wald_loses_it():
    wald = ar = flagged = 0
    reps = 60
    for s in range(reps):
        b, p, q, z, zn = draw(1000 + s, n_bonds=12, per=12, strength=0.06)
        r = fit_elasticity_iv(b, p, q, z, zn)
        wald += covers(r)
        ar += ar_covers(r)
        flagged += r.weak_instrument is True
    print("weak IV: flagged", flagged / reps, "AR coverage", ar / reps, "Wald coverage", wald / reps)
    assert flagged / reps > 0.8  # the weakness is flagged almost always
    assert ar / reps >= 0.85  # AR is valid whatever the strength (nominal 95%, generous bound)
    assert wald / reps < ar / reps - 0.03  # and the conventional interval is visibly worse


def test_cluster_robust_errors_restore_coverage_under_serial_correlation_within_bonds():
    hc = cl = 0
    reps = 50
    for s in range(reps):
        b, p, q, z, zn = draw(2000 + s, n_bonds=40, per=25, strength=1.5, rho=0.9)
        hc += covers(fit_elasticity_iv(b, p, q, z, zn))
        cl += covers(fit_elasticity_iv(b, p, q, z, zn, clusters=b))
    print("serial correlation: HC1 coverage", hc / reps, "cluster coverage", cl / reps)
    assert cl / reps >= 0.88
    assert hc / reps < cl / reps - 0.05  # ignoring the dependence gives a visibly worse (too narrow) interval


def test_hansen_j_rejects_an_invalid_instrument_more_often_than_a_valid_one():
    rej = {"valid": 0, "bad": 0}
    reps = 50
    for s in range(reps):
        for inv, label in ((0.0, "valid"), (3.0, "bad")):
            b, p, q, z, zn = draw(3000 + s, n_bonds=10, per=30, strength=1.0, invalid=inv, n_instr=2)
            r = fit_elasticity_iv(b, p, q, z, zn)
            rej[label] += r.hansen_j_p is not None and r.hansen_j_p < 0.05
    print("Hansen J rejection rates", {k: v / reps for k, v in rej.items()})
    assert rej["valid"] / reps < 0.12 and rej["bad"] / reps > 0.5


def test_2sls_is_close_to_the_truth_where_ols_is_not():
    ols, iv = [], []
    for s in range(60):
        b, p, q, z, zn = draw(4000 + s, n_bonds=10, per=40, strength=1.5)
        r = fit_elasticity_iv(b, p, q, z, zn)
        ols.append(r.ols_elasticity)
        iv.append(r.elasticity)
    print("mean OLS", np.mean(ols), "mean 2SLS", np.mean(iv))
    assert abs(np.mean(iv) - BETA) < 0.1 < abs(np.mean(ols) - BETA)
