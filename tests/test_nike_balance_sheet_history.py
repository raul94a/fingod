import json
import pytest

from src.downloader import download_companyfacts
from src.parsers.balance_sheet import (
    BalanceSheet,
    list_available_10k_years,
    parse_balance_sheet,
    parse_balance_sheet_history,
)

M = 1_000_000


@pytest.fixture(scope="module")
def nike_companyfacts():
    facts_path = download_companyfacts("NKE")
    return json.loads(facts_path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def nike_history_5y(nike_companyfacts):
    return parse_balance_sheet_history(nike_companyfacts, ticker="NKE", last_n=5)


def test_list_available_10k_years_is_sorted_and_complete(nike_companyfacts):
    years = list_available_10k_years(nike_companyfacts)

    assert len(years) >= 10
    assert all(isinstance(y, int) for y in years)
    # Estrictamente creciente (ordenado y sin duplicados)
    assert years == sorted(set(years))
    assert {2022, 2023, 2024, 2025, 2026}.issubset(years)


def test_history_returns_last_n_distinct_10k_filings(nike_companyfacts, nike_history_5y):
    available_years = list_available_10k_years(nike_companyfacts)

    assert len(nike_history_5y) == 5
    assert all(isinstance(bs, BalanceSheet) for bs in nike_history_5y)
    assert [bs.fiscal_year for bs in nike_history_5y] == available_years[-5:]

    # Cada ejercicio debe provenir de su propio 10-K (no leer el mismo dos veces)
    accns = [bs.accession_number for bs in nike_history_5y]
    assert len(set(accns)) == 5

    # Nike cierra año fiscal el 31 de mayo
    for bs in nike_history_5y:
        assert bs.ticker == "NKE"
        assert bs.period_end == f"{bs.fiscal_year}-05-31"


def test_history_accounting_invariants(nike_history_5y):
    for bs in nike_history_5y:
        assert bs.cash_and_equivalents > 0
        assert 0 < bs.current_assets < bs.total_assets
        assert 0 < bs.current_liabilities < bs.total_liabilities < bs.total_assets
        assert bs.working_capital == pytest.approx(
            bs.current_assets - bs.current_liabilities
        )


def test_history_matches_single_year_parser(nike_companyfacts, nike_history_5y):
    by_year = {bs.fiscal_year: bs for bs in nike_history_5y}
    single_2026 = parse_balance_sheet(nike_companyfacts, ticker="NKE", fiscal_year=2026)

    assert by_year[2026] == single_2026


def test_history_spot_check_real_10k_values(nike_history_5y):
    """Comprueba cifras reales de 3 ejercicios seguidos para detectar cruces de columnas."""
    by_year = {bs.fiscal_year: bs for bs in nike_history_5y}

    # FY2024 (cierre 2024-05-31)
    assert by_year[2024].cash_and_equivalents == pytest.approx(9_860 * M)
    assert by_year[2024].current_assets == pytest.approx(25_382 * M)
    assert by_year[2024].total_assets == pytest.approx(38_110 * M)

    # FY2025 (cierre 2025-05-31, 10-K 0000320187-25-000047)
    assert by_year[2025].accession_number == "0000320187-25-000047"
    assert by_year[2025].cash_and_equivalents == pytest.approx(7_464 * M)
    assert by_year[2025].current_assets == pytest.approx(23_362 * M)
    assert by_year[2025].total_assets == pytest.approx(36_579 * M)
    assert by_year[2025].total_liabilities == pytest.approx(23_366 * M)

    # FY2026 (cierre 2026-05-31, 10-K 0000320187-26-000088)
    assert by_year[2026].accession_number == "0000320187-26-000088"
    assert by_year[2026].cash_and_equivalents == pytest.approx(7_563 * M)
    assert by_year[2026].current_assets == pytest.approx(24_603 * M)
    assert by_year[2026].total_assets == pytest.approx(38_410 * M)


def test_history_last_n_slicing_and_full_history(nike_companyfacts, nike_history_5y):
    history_3y = parse_balance_sheet_history(nike_companyfacts, ticker="NKE", last_n=3)
    assert history_3y == nike_history_5y[-3:]

    full_history = parse_balance_sheet_history(
        nike_companyfacts, ticker="NKE", last_n=None
    )
    assert len(full_history) >= len(nike_history_5y)
    assert full_history[-5:] == nike_history_5y