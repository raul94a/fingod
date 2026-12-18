import pytest

from src.downloader import download_companyfacts
from src.parsers.balance_sheet import parse_balance_sheet_from_file

M = 1_000_000


@pytest.fixture(scope="module")
def nike_fy2026_bs():
    facts_path = download_companyfacts("NKE")
    return parse_balance_sheet_from_file(facts_path, ticker="NKE", fiscal_year=2026)


def test_nike_fy2026_metadata(nike_fy2026_bs):
    assert nike_fy2026_bs.ticker == "NKE"
    assert nike_fy2026_bs.fiscal_year == 2026
    assert nike_fy2026_bs.period_end == "2026-05-31"
    assert nike_fy2026_bs.accession_number == "0000320187-26-000088"


def test_nike_fy2026_balance_sheet_values(nike_fy2026_bs):
    assert nike_fy2026_bs.cash_and_equivalents == pytest.approx(7_563 * M)
    assert nike_fy2026_bs.current_assets == pytest.approx(24_603 * M)
    assert nike_fy2026_bs.total_assets == pytest.approx(38_410 * M)
    assert nike_fy2026_bs.current_liabilities == pytest.approx(12_547 * M)
    assert nike_fy2026_bs.total_liabilities == pytest.approx(23_545 * M)


def test_nike_fy2026_working_capital(nike_fy2026_bs):
    # Capital circulante = 24.603M - 12.547M = 12.056M
    assert nike_fy2026_bs.working_capital == pytest.approx(12_056 * M)
    assert nike_fy2026_bs.working_capital == (
        nike_fy2026_bs.current_assets - nike_fy2026_bs.current_liabilities
    )
def test_nike_fy2026_damodaran_balance_fields(nike_fy2026_bs):
    bs = nike_fy2026_bs
    print(
        f"\n[NKE FY2026 BS+] TotalCash=${bs.total_cash/1e6:,.0f}M "
        f"(Cash=${bs.cash_and_equivalents/1e6:,.0f}M + STI=${bs.short_term_investments/1e6:,.0f}M [{bs.sources['short_term_investments']}]) | "
        f"TotalDebt=${bs.total_debt/1e6:,.0f}M "
        f"(ST=${bs.short_term_debt/1e6:,.0f}M [{bs.sources['short_term_debt']}] + "
        f"LT=${bs.long_term_debt/1e6:,.0f}M [{bs.sources['long_term_debt']}]) | "
        f"Equity=${bs.stockholders_equity/1e6:,.0f}M | "
        f"NCWC=${bs.non_cash_working_capital/1e6:,.0f}M | "
        f"InvestedCap=${bs.invested_capital/1e6:,.0f}M"
    )

    assert bs.stockholders_equity == pytest.approx(14_865 * M)
    assert bs.total_assets == pytest.approx(bs.total_liabilities + bs.stockholders_equity)
    assert bs.total_cash >= bs.cash_and_equivalents
    assert bs.total_debt > 0
    assert bs.non_cash_working_capital == pytest.approx(
        (bs.current_assets - bs.total_cash) - (bs.current_liabilities - bs.short_term_debt)
    )
    assert bs.invested_capital == pytest.approx(
        bs.stockholders_equity + bs.total_debt - bs.total_cash
    )
    assert bs.short_term_investments == pytest.approx(1_464 * M)
    assert bs.total_cash == pytest.approx(9_027 * M)
    assert bs.short_term_debt == pytest.approx(2_000 * M)
    assert bs.long_term_debt == pytest.approx(5_942 * M)
    assert bs.total_debt == pytest.approx(7_942 * M)
    assert bs.non_cash_working_capital == pytest.approx(5_029 * M)
    assert bs.invested_capital == pytest.approx(13_780 * M)