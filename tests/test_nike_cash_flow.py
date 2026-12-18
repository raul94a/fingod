import json
from datetime import date
import pytest

from src.downloader import download_companyfacts
from src.parsers.cash_flow import (
    CashFlowStatement,
    list_available_10k_cf_years,
    parse_cash_flow,
    parse_cash_flow_history,
)


@pytest.fixture(scope="module")
def nike_companyfacts():
    facts_path = download_companyfacts("NKE")
    return json.loads(facts_path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def nike_fy2026_cf(nike_companyfacts):
    return parse_cash_flow(nike_companyfacts, ticker="NKE", fiscal_year=2026)


@pytest.fixture(scope="module")
def nike_cf_history_5y(nike_companyfacts):
    return parse_cash_flow_history(nike_companyfacts, ticker="NKE", last_n=5)


def test_nike_fy2026_cf_metadata(nike_fy2026_cf):
    assert nike_fy2026_cf.ticker == "NKE"
    assert nike_fy2026_cf.fiscal_year == 2026
    assert nike_fy2026_cf.period_start == "2025-06-01"
    assert nike_fy2026_cf.period_end == "2026-05-31"
    assert nike_fy2026_cf.accession_number == "0000320187-26-000088"

    days = (
        date.fromisoformat(nike_fy2026_cf.period_end)
        - date.fromisoformat(nike_fy2026_cf.period_start)
    ).days
    assert 360 <= days <= 370


def test_nike_fy2026_cf_invariants(nike_fy2026_cf):
    cf = nike_fy2026_cf
    print(
        f"\n[NKE FY2026 CF] CFO=${cf.operating_cash_flow/1e6:,.0f}M | "
        f"CFI=${cf.investing_cash_flow/1e6:,.0f}M | "
        f"CFF=${cf.financing_cash_flow/1e6:,.0f}M | "
        f"D&A=${cf.depreciation_amortization/1e6:,.0f}M ({cf.sources['depreciation_amortization']}) | "
        f"CapEx=${cf.capex/1e6:,.0f}M ({cf.sources['capex']}) | "
        f"NetCapEx=${cf.net_capex/1e6:,.0f}M | "
        f"FCF=${cf.free_cash_flow/1e6:,.0f}M"
    )

    assert cf.operating_cash_flow > 0
    assert cf.depreciation_amortization > 0
    assert cf.capex > 0
    assert cf.net_capex == pytest.approx(cf.capex - cf.depreciation_amortization)
    assert cf.free_cash_flow == pytest.approx(cf.operating_cash_flow - cf.capex)


def test_nike_cf_history_5y_structure(nike_companyfacts, nike_cf_history_5y):
    available_years = list_available_10k_cf_years(nike_companyfacts)
    assert len(available_years) >= 10
    assert available_years == sorted(set(available_years))

    assert len(nike_cf_history_5y) == 5
    assert all(isinstance(c, CashFlowStatement) for c in nike_cf_history_5y)
    assert [c.fiscal_year for c in nike_cf_history_5y] == available_years[-5:]
    assert len({c.accession_number for c in nike_cf_history_5y}) == 5

    for c in nike_cf_history_5y:
        assert c.period_end == f"{c.fiscal_year}-05-31"
        assert c.depreciation_amortization > 0
        assert c.capex > 0


def test_nike_cf_history_matches_single_and_slicing(
    nike_companyfacts, nike_fy2026_cf, nike_cf_history_5y
):
    by_year = {c.fiscal_year: c for c in nike_cf_history_5y}
    assert by_year[2026] == nike_fy2026_cf

    history_3y = parse_cash_flow_history(nike_companyfacts, ticker="NKE", last_n=3)
    assert history_3y == nike_cf_history_5y[-3:]