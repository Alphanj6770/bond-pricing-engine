"""Seeded synthetic demand data with a transparent data-generating process.

log_price = log(ref_b) + sigma_p * z1 (+ gamma * sigma_p * u for the endogenous design)
log_q     = alpha_b + beta * (log_price - log ref_b) + theta * market_rate_centred + noise (+ u)

`cost_shifter` = z1 + instrument_noise * e is an observed, noisy proxy of the exogenous price driver z1 (think of a
dealer funding-cost or supply shock). It moves price but enters demand only through price, so it is a valid but
imperfect instrument. `e` comes from a SEPARATE generator seeded with (seed, 1), so adding the column changed no other
column for any seed.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import numpy as np

DGP = Literal["exogenous", "heteroskedastic", "endogenous"]
IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class SynthData:
    bond_ids: list[str]
    price: np.ndarray
    quantity: np.ndarray
    market_rate: np.ndarray
    liquidity_score: np.ndarray
    cost_shifter: np.ndarray


def generate(
    seed: int,
    bond_refs: dict[str, float],
    n_per_bond: int,
    beta: float,
    dgp: DGP = "exogenous",
    sigma_p: float = 0.02,
    sigma_q: float = 0.3,
    theta_rate: float = -4.0,
    theta_liq: float = 0.5,
    gamma: float = 1.0,
    sigma_u: float = 0.1,
    noiseless: bool = False,
    instrument_noise: float = 1.0,
) -> SynthData:
    rng = np.random.default_rng(seed)
    rng_iv = np.random.default_rng([seed, 1])  # separate stream: the instrument never perturbs the other columns
    ids: list[str] = []
    prices: list[float] = []
    qty: list[float] = []
    rates: list[float] = []
    liqs: list[float] = []
    costs: list[float] = []
    for k, (bid, ref) in enumerate(sorted(bond_refs.items())):
        alpha = 4.0 + 0.2 * k
        z1 = rng.standard_normal(n_per_bond)
        x = sigma_p * z1
        rate = 0.07 + 0.01 * rng.standard_normal(n_per_bond)
        liq = rng.uniform(0.2, 1.0, n_per_bond)
        eps = rng.standard_normal(n_per_bond) * sigma_q
        if dgp == "heteroskedastic":
            eps = eps * (1.0 + 40.0 * np.abs(x))
        u = np.zeros(n_per_bond)
        if dgp == "endogenous":
            u = sigma_u * rng.standard_normal(n_per_bond)
            x = x + gamma * u * sigma_p  # price responds to the unobserved demand shock
        if noiseless:
            eps = np.zeros(n_per_bond)
            u = np.zeros(n_per_bond)
        logq = alpha + beta * x + theta_rate * (rate - 0.07) + theta_liq * liq + eps + u
        ids += [bid] * n_per_bond
        prices += list(ref * np.exp(x))
        qty += list(np.exp(logq))
        rates += list(rate)
        liqs += list(liq)
        costs += list(z1 + instrument_noise * rng_iv.standard_normal(n_per_bond))
    return SynthData(ids, np.array(prices), np.array(qty), np.array(rates), np.array(liqs), np.array(costs))


def write_csv(path: str | Path, data: SynthData, source: str = "synthetic", with_instrument: bool = False) -> None:
    start = datetime(2026, 12, 1, 10, 0, tzinfo=IST)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")  # byte-identical to the committed (LF) files
        w.writerow(
            [
                "observation_id",
                "bond_id",
                "observed_at",
                "clean_price_per_100",
                "quantity_demanded",
                "market_rate",
                "liquidity_score",
                *(["cost_shifter"] if with_instrument else []),
                "source",
            ]
        )
        for i, b in enumerate(data.bond_ids):
            ts = (start + timedelta(minutes=7 * i)).isoformat()
            w.writerow(
                [
                    f"obs{i + 1:05d}",
                    b,
                    ts,
                    f"{data.price[i]:.6f}",
                    f"{data.quantity[i]:.6f}",
                    f"{data.market_rate[i]:.6f}",
                    f"{data.liquidity_score[i]:.6f}",
                    *([f"{data.cost_shifter[i]:.6f}"] if with_instrument else []),
                    source,
                ]
            )


def true_log_ratio(beta: float, delta: float) -> float:
    return beta * math.log1p(delta)
