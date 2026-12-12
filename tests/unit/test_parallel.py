"""Process-parallel pricing must equal the serial pipeline exactly (order, numbers, typed errors)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest

from bondforge.errors import SettlementError, ValidationError
from bondforge.market.curve import compile_market
from bondforge.parallel import check_workers, price_portfolio
from bondforge.pipeline import compile_rows, price_rows, resolve_rows
from bondforge.synth_portfolio import default_calendars, generate_market, generate_portfolio


@pytest.fixture(scope="module")
def book():
    specs = generate_portfolio(240, 11)
    # rejected rows in different slices: their typed errors and positions must survive the process boundary
    specs[3] = replace(specs[3], calendar_id="NO_SUCH_CALENDAR")
    specs[200] = replace(specs[200], curve_id="NO_SUCH_CURVE")
    return specs, default_calendars(), compile_market(generate_market(11))


def _serial(specs, cals, market, engine, settle=None):
    return price_rows(resolve_rows(compile_rows(specs, cals), market, settle), market, engine=engine)


@pytest.mark.parametrize("engine", ["batch", "scalar"])
def test_parallel_equals_serial_bit_for_bit(book, engine):
    specs, cals, market = book
    serial = _serial(specs, cals, market, engine)
    par = price_portfolio(specs, cals, market, engine=engine, workers=2, parallel_threshold=0)
    assert json.dumps(par) == json.dumps(serial)  # same order, same floats, same error rows
    failed = {r["bond_id"]: r["error_type"] for r in par if r["status"] != "OK"}
    assert failed.get(specs[3].bond_id) == "ValidationError"
    assert failed.get(specs[200].bond_id) == "CurveDomainError"


def test_parallel_with_explicit_settlement(book):
    specs, cals, market = book
    settle = date(2026, 12, 14)
    serial = _serial(specs, cals, market, "batch", settle)
    par = price_portfolio(specs, cals, market, settlement_date=settle, workers=3, parallel_threshold=0)
    assert json.dumps(par) == json.dumps(serial)


def test_small_portfolio_stays_serial_and_equal(book):
    specs, cals, market = book
    assert json.dumps(price_portfolio(specs[:10], cals, market, workers=4)) == json.dumps(
        _serial(specs[:10], cals, market, "batch")
    )


def test_settlement_before_valuation_is_rejected_up_front(book):
    specs, cals, market = book
    with pytest.raises(SettlementError):
        price_portfolio(specs, cals, market, settlement_date=date(2020, 1, 1), workers=2, parallel_threshold=0)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "2"])
def test_workers_must_be_positive_int(bad):
    with pytest.raises(ValidationError):
        check_workers(bad)


def test_empty_portfolio(book):
    _, cals, market = book
    assert price_portfolio([], cals, market, workers=4, parallel_threshold=0) == []
