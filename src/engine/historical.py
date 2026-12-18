from dataclasses import dataclass
from statistics import mean
from typing import Any

from src.parsers.balance_sheet import BalanceSheet, parse_balance_sheet_history
from src.parsers.cash_flow import CashFlowStatement, parse_cash_flow_history
from src.parsers.income_statement import IncomeStatement, parse_income_statement_history


@dataclass(frozen=True)
class HistoricalMetrics:
    """Métricas operativas y de flujo de caja estilo Damodaran para un año fiscal."""

    ticker: str
    fiscal_year: int
    period_end: str
    revenues: float
    ebit: float
    effective_tax_rate: float
    nopat: float
    capex: float
    depreciation_amortization: float
    net_capex: float
    non_cash_working_capital: float
    delta_ncwc: float
    reinvestment: float
    fcff: float
    invested_capital_start: float
    invested_capital_end: float
    total_cash: float
    total_debt: float
    revenue_growth: float | None = None
    long_term_investments: float = 0.0

    @property
    def operating_margin(self) -> float:
        return self.ebit / self.revenues if self.revenues else 0.0

    @property
    def reinvestment_rate(self) -> float | None:
        """Tasa de reinversión = Reinversión / NOPAT."""
        if self.nopat <= 0:
            return None
        return self.reinvestment / self.nopat

    @property
    def roic(self) -> float | None:
        """ROIC = NOPAT / Capital invertido al inicio del ejercicio."""
        if self.invested_capital_start <= 0:
            return None
        return self.nopat / self.invested_capital_start

    @property
    def implied_fundamental_growth(self) -> float | None:
        """Crecimiento fundamental (Damodaran) = Tasa de reinversión × ROIC."""
        if self.reinvestment_rate is None or self.roic is None:
            return None
        return self.reinvestment_rate * self.roic


def build_historical_metrics(
    balance_sheets: list[BalanceSheet],
    income_statements: list[IncomeStatement],
    cash_flows: list[CashFlowStatement],
) -> list[HistoricalMetrics]:
    """
    Cruza los 3 estados por año fiscal y calcula ΔNCWC, Reinversión, FCFF y ROIC.
    Requiere el balance del año anterior (t-1) para cada ejercicio t calculado.
    """
    bs_by_yr = {b.fiscal_year: b for b in balance_sheets}
    inc_by_yr = {i.fiscal_year: i for i in income_statements}
    cf_by_yr = {c.fiscal_year: c for c in cash_flows}

    common_years = sorted(set(bs_by_yr) & set(inc_by_yr) & set(cf_by_yr))
    metrics: list[HistoricalMetrics] = []

    for fy in common_years:
        prev_bs = bs_by_yr.get(fy - 1)
        if prev_bs is None:
            continue

        bs = bs_by_yr[fy]
        inc = inc_by_yr[fy]
        cf = cf_by_yr[fy]
        prev_inc = inc_by_yr.get(fy - 1)

        delta_ncwc = bs.non_cash_working_capital - prev_bs.non_cash_working_capital
        reinvestment = cf.net_capex + delta_ncwc
        fcff = inc.nopat - reinvestment

        rev_growth = None
        if prev_inc is not None and prev_inc.revenues > 0:
            rev_growth = (inc.revenues / prev_inc.revenues) - 1.0

        metrics.append(
            HistoricalMetrics(
                ticker=bs.ticker,
                fiscal_year=fy,
                period_end=bs.period_end,
                revenues=inc.revenues,
                long_term_investments=bs.long_term_investments,
                ebit=inc.operating_income,
                effective_tax_rate=inc.effective_tax_rate,
                nopat=inc.nopat,
                capex=cf.capex,
                depreciation_amortization=cf.depreciation_amortization,
                net_capex=cf.net_capex,
                non_cash_working_capital=bs.non_cash_working_capital,
                delta_ncwc=delta_ncwc,
                reinvestment=reinvestment,
                fcff=fcff,
                invested_capital_start=prev_bs.invested_capital,
                invested_capital_end=bs.invested_capital,
                total_cash=bs.total_cash,
                total_debt=bs.total_debt,
                revenue_growth=rev_growth,
            )
        )

    return metrics


def extract_historical_metrics(
    companyfacts: dict[str, Any],
    ticker: str,
    last_n: int = 5,
) -> list[HistoricalMetrics]:
    """Parsea los 3 estados y devuelve los últimos N años de métricas FCFF."""
    fetch_n = last_n + 1
    bs_hist = parse_balance_sheet_history(companyfacts, ticker=ticker, last_n=fetch_n)
    inc_hist = parse_income_statement_history(companyfacts, ticker=ticker, last_n=fetch_n)
    cf_hist = parse_cash_flow_history(companyfacts, ticker=ticker, last_n=fetch_n)
    return build_historical_metrics(bs_hist, inc_hist, cf_hist)[-last_n:]


def summarize_history(metrics: list[HistoricalMetrics]) -> dict[str, float | None]:
    """Resume medias históricas útiles como punto de partida para supuestos DCF."""
    if not metrics:
        return {}

    valid_growth = [m.revenue_growth for m in metrics if m.revenue_growth is not None]
    valid_reinv = [m.reinvestment_rate for m in metrics if m.reinvestment_rate is not None]
    valid_roic = [m.roic for m in metrics if m.roic is not None]

    # Tasa de reinversión agregada = Σ Reinversión / Σ NOPAT (suaviza picos de inventario)
    total_nopat = sum(m.nopat for m in metrics)
    total_reinv = sum(m.reinvestment for m in metrics)
    agg_reinv_rate = total_reinv / total_nopat if total_nopat > 0 else None

    return {
        "avg_operating_margin": mean(m.operating_margin for m in metrics),
        "avg_effective_tax_rate": mean(m.effective_tax_rate for m in metrics),
        "avg_revenue_growth": mean(valid_growth) if valid_growth else None,
        "avg_reinvestment_rate": mean(valid_reinv) if valid_reinv else None,
        "aggregate_reinvestment_rate": agg_reinv_rate,
        "avg_roic": mean(valid_roic) if valid_roic else None,
    }