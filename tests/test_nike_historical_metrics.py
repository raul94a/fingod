import json
import pytest

from src.downloader import download_companyfacts
from src.engine.historical import (
    HistoricalMetrics,
    extract_historical_metrics,
    summarize_history,
)


@pytest.fixture(scope="module")
def nike_companyfacts():
    facts_path = download_companyfacts("NKE")
    return json.loads(facts_path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def nike_metrics_5y(nike_companyfacts):
    return extract_historical_metrics(nike_companyfacts, ticker="NKE", last_n=5)


def test_nike_historical_metrics_5y_table_and_identities(nike_metrics_5y):
    assert len(nike_metrics_5y) == 5
    assert all(isinstance(m, HistoricalMetrics) for m in nike_metrics_5y)

    # Años estrictamente crecientes y consecutivos
    years = [m.fiscal_year for m in nike_metrics_5y]
    assert years == list(range(years[0], years[0] + 5))

    print("\n--- NKE HISTÓRICO FCFF (en $M) ---")
    print(
        f"{'FY':<6} {'Rev':>8} {'EBIT':>7} {'NOPAT':>7} "
        f"{'NetCapEx':>9} {'dNCWC':>8} {'Reinv':>8} {'FCFF':>8} {'Reinv%':>8} {'ROIC':>7}"
    )
    for m in nike_metrics_5y:
        rr = f"{m.reinvestment_rate:.1%}" if m.reinvestment_rate is not None else "n/a"
        roic = f"{m.roic:.1%}" if m.roic is not None else "n/a"
        print(
            f"{m.fiscal_year:<6} "
            f"{m.revenues/1e6:>8,.0f} "
            f"{m.ebit/1e6:>7,.0f} "
            f"{m.nopat/1e6:>7,.0f} "
            f"{m.net_capex/1e6:>9,.0f} "
            f"{m.delta_ncwc/1e6:>8,.0f} "
            f"{m.reinvestment/1e6:>8,.0f} "
            f"{m.fcff/1e6:>8,.0f} "
            f"{rr:>8} "
            f"{roic:>7}"
        )

        # Identidades fundamentales de Damodaran
        assert m.net_capex == pytest.approx(m.capex - m.depreciation_amortization)
        assert m.reinvestment == pytest.approx(m.net_capex + m.delta_ncwc)
        assert m.fcff == pytest.approx(m.nopat - m.reinvestment)
        assert m.nopat == pytest.approx(m.ebit * (1.0 - m.effective_tax_rate))
        if m.reinvestment_rate is not None and m.roic is not None:
            assert m.implied_fundamental_growth == pytest.approx(
                m.reinvestment_rate * m.roic
            )

    summary = summarize_history(nike_metrics_5y)
    print(
        f"\n[RESUMEN 5Y] OpMargin={summary['avg_operating_margin']:.1%} | "
        f"Tax={summary['avg_effective_tax_rate']:.1%} | "
        f"AggReinv={summary['aggregate_reinvestment_rate']:.1%} | "
        f"AvgROIC={summary['avg_roic']:.1%}"
    )
    assert summary["avg_roic"] is not None and summary["avg_roic"] > 0


def test_nike_fy2026_metrics_match_individual_parsers(nike_metrics_5y):
    fy26 = {m.fiscal_year: m for m in nike_metrics_5y}[2026]
    M = 1_000_000

    assert fy26.revenues == pytest.approx(46_398 * M)
    assert fy26.ebit == pytest.approx(3_797 * M)
    assert fy26.capex == pytest.approx(684 * M)
    assert fy26.depreciation_amortization == pytest.approx(747 * M)
    assert fy26.net_capex == pytest.approx(-63 * M)
    assert fy26.total_cash == pytest.approx(9_027 * M)
    assert fy26.total_debt == pytest.approx(7_942 * M)