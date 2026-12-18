import json
from datetime import date
import pytest

from src.downloader import download_companyfacts
from src.parsers.income_statement import (
    IncomeStatement,
    list_available_10k_income_years,
    parse_income_statement,
    parse_income_statement_history,
)


@pytest.fixture(scope="module")
def nike_companyfacts():
    facts_path = download_companyfacts("NKE")
    return json.loads(facts_path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def nike_fy2026_inc(nike_companyfacts):
    return parse_income_statement(nike_companyfacts, ticker="NKE", fiscal_year=2026)


@pytest.fixture(scope="module")
def nike_inc_history_5y(nike_companyfacts):
    return parse_income_statement_history(nike_companyfacts, ticker="NKE", last_n=5)


def test_nike_fy2026_income_metadata(nike_fy2026_inc):
    assert nike_fy2026_inc.ticker == "NKE"
    assert nike_fy2026_inc.fiscal_year == 2026
    assert nike_fy2026_inc.period_start == "2025-06-01"
    assert nike_fy2026_inc.period_end == "2026-05-31"
    assert nike_fy2026_inc.accession_number == "0000320187-26-000088"

    days = (
        date.fromisoformat(nike_fy2026_inc.period_end)
        - date.fromisoformat(nike_fy2026_inc.period_start)
    ).days
    assert 360 <= days <= 370


def test_nike_fy2026_accounting_identities(nike_fy2026_inc):
    inc = nike_fy2026_inc

    # Imprime tabla de auditoría al ejecutar pytest -s para contrastar con 2026_10K.xlsx
    print(
        f"\n[NKE FY2026] Rev=${inc.revenues/1e6:,.0f}M | "
        f"COGS=${inc.cost_of_revenue/1e6:,.0f}M | "
        f"GP=${inc.gross_profit/1e6:,.0f}M | "
        f"EBIT=${inc.operating_income/1e6:,.0f}M ({inc.sources['operating_income']}) | "
        f"EBT=${inc.pretax_income/1e6:,.0f}M | "
        f"Tax=${inc.tax_expense/1e6:,.0f}M ({inc.effective_tax_rate:.2%}) | "
        f"NI=${inc.net_income/1e6:,.0f}M | "
        f"NOPAT=${inc.nopat/1e6:,.0f}M"
    )

    assert inc.revenues > 0
    assert inc.gross_profit == pytest.approx(inc.revenues - inc.cost_of_revenue)
    assert inc.net_income == pytest.approx(inc.pretax_income - inc.tax_expense)
    assert 0.25 < inc.gross_margin < 0.65
    assert inc.nopat == pytest.approx(
        inc.operating_income * (1.0 - inc.effective_tax_rate)
    )


def test_nike_income_history_5y_structure_and_invariants(
    nike_companyfacts, nike_inc_history_5y
):
    available_years = list_available_10k_income_years(nike_companyfacts)
    assert len(available_years) >= 10
    assert available_years == sorted(set(available_years))

    assert len(nike_inc_history_5y) == 5
    assert all(isinstance(s, IncomeStatement) for s in nike_inc_history_5y)
    assert [s.fiscal_year for s in nike_inc_history_5y] == available_years[-5:]

    # Cada ejercicio debe salir de su propio 10-K
    accns = [s.accession_number for s in nike_inc_history_5y]
    assert len(set(accns)) == 5

    for s in nike_inc_history_5y:
        assert s.period_end == f"{s.fiscal_year}-05-31"
        assert s.gross_profit == pytest.approx(s.revenues - s.cost_of_revenue)
        assert s.net_income == pytest.approx(s.pretax_income - s.tax_expense)
        assert s.revenues > s.gross_profit > s.operating_income > 0


def test_nike_income_history_matches_single_and_slicing(
    nike_companyfacts, nike_fy2026_inc, nike_inc_history_5y
):
    by_year = {s.fiscal_year: s for s in nike_inc_history_5y}
    assert by_year[2026] == nike_fy2026_inc

    history_3y = parse_income_statement_history(nike_companyfacts, ticker="NKE", last_n=3)
    assert history_3y == nike_inc_history_5y[-3:]
def test_nike_fy2026_exact_values(nike_fy2026_inc):
    M = 1_000_000
    assert nike_fy2026_inc.revenues == pytest.approx(46_398 * M)
    assert nike_fy2026_inc.cost_of_revenue == pytest.approx(26_487 * M)
    assert nike_fy2026_inc.gross_profit == pytest.approx(19_911 * M)
    assert nike_fy2026_inc.operating_income == pytest.approx(3_797 * M)
    assert nike_fy2026_inc.pretax_income == pytest.approx(3_900 * M)
    assert nike_fy2026_inc.tax_expense == pytest.approx(792 * M)
    assert nike_fy2026_inc.net_income == pytest.approx(3_108 * M)