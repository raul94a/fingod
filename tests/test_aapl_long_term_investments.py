import json
import pytest

from src.downloader import download_companyfacts
from src.engine.dcf import CompanyInputs, ValuationParams, run_dcf
from src.parsers.balance_sheet import parse_balance_sheet

M = 1_000_000


@pytest.fixture(scope="module")
def aapl_companyfacts():
    facts_path = download_companyfacts("AAPL")
    return json.loads(facts_path.read_text(encoding="utf-8"))


def test_aapl_fy2026_long_term_investments_and_ncwc_isolation(aapl_companyfacts):
    bs = parse_balance_sheet(aapl_companyfacts, ticker="AAPL", fiscal_year=2026)

    assert bs.long_term_investments == pytest.approx(80_213 * M)
    assert bs.sources["long_term_investments"] == "MarketableSecuritiesNoncurrent"
    assert bs.total_cash_and_investments == pytest.approx(
        bs.total_cash + bs.long_term_investments
    )

    # NCWC solo excluye tesorería CORRIENTE (nunca inversiones no corrientes)
    assert bs.non_cash_working_capital == pytest.approx(
        (bs.current_assets - bs.total_cash)
        - (bs.current_liabilities - bs.short_term_debt)
    )

    # Invested capital sí excluye toda la liquidez no operativa (corriente + LP)
    assert bs.invested_capital == pytest.approx(
        bs.stockholders_equity + bs.total_debt - bs.total_cash_and_investments
    )


def test_dcf_bridge_adds_long_term_investments_per_share():
    params = ValuationParams(
        g_growth=0.08,
        reinv_rate=0.15,
        wacc_growth=0.085,
        wacc_stable=0.070,
        g_stable=0.03,
        stable_roic=0.35,
    )
    base_inputs = CompanyInputs(
        base_nopat=131_201.0,
        total_cash=56_722.0,
        total_debt=80_111.0,
        shares_outstanding=14_720.31,
        long_term_investments=0.0,
    )
    with_lti = CompanyInputs(
        base_nopat=131_201.0,
        total_cash=56_722.0,
        total_debt=80_111.0,
        shares_outstanding=14_720.31,
        long_term_investments=80_213.0,
    )

    res_base = run_dcf(base_inputs, params)
    res_lti = run_dcf(with_lti, params)

    assert res_lti.operating_value == pytest.approx(res_base.operating_value)
    assert res_lti.equity_value - res_base.equity_value == pytest.approx(80_213.0)
    assert res_lti.value_per_share - res_base.value_per_share == pytest.approx(
        80_213.0 / 14_720.31
    )