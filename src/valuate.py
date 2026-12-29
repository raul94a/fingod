import argparse
import json
import re

from src.alert.alert import alert_message
from src.downloader import download_companyfacts
from src.engine.dcf import (
    CompanyInputs,
    ValuationParams,
    reverse_dcf_growth,
    run_dcf,
    sensitivity_2d,
)
from src.engine.historical import extract_historical_metrics, summarize_history
from src.parsers.balance_sheet import parse_balance_sheet
from src.parsers.shares import extract_shares_outstanding

UNIT_SCALES: dict[str, tuple[float, str, str]] = {
    "USD": (1.0, "USD", ""),
    "K": (1_000.0, "$K", "K"),
    "M": (1_000_000.0, "$M", "M"),
    "B": (1_000_000_000.0, "$B", "B"),
}


def resolve_display_unit(unit_arg: str, latest_revenue: float) -> tuple[float, str, str]:
    """Devuelve (divisor, etiqueta_moneda, sufijo_acciones) según --unit o tamaño."""
    u = unit_arg.upper()
    if u == "AUTO":
        u = "K" if abs(latest_revenue) < 1_000_000_000 else "M"
    if u not in UNIT_SCALES:
        raise ValueError(f"Unidad no soportada: {unit_arg}")
    return UNIT_SCALES[u]


def parse_money_amount(raw: str) -> float:
    """Convierte importes como '450K', '4500M', '1.2B' o '250000' a dólares exactos."""
    text = raw.strip().replace(",", "").replace("$", "").upper()
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)([KMB]?)", text)
    if not match:
        raise ValueError(
            f"Importe inválido: '{raw}'. Usa sufijos K/M/B (ej. 450K, 4500M) o USD exactos."
        )
    mult = {"": 1.0, "K": 1_000.0, "M": 1_000_000.0, "B": 1_000_000_000.0}[match.group(2)]
    return float(match.group(1)) * mult

def print_historical_section(metrics, summary, scale: float, unit_label: str) -> None:
    ticker = metrics[-1].ticker
    print(f"\n=== 1. HISTÓRICO FCFF: {ticker} ({len(metrics)} años, en {unit_label}) ===")
    print(
        f"{'FY':<6} {'Rev':>11} {'EBIT':>10} {'NOPAT':>10} "
        f"{'NetCapEx':>10} {'dNCWC':>10} {'Reinv':>10} {'FCFF':>10} {'Reinv%':>8} {'ROIC':>7}"
    )
    print("-" * 101)
    for m in metrics:
        rr = f"{m.reinvestment_rate:.1%}" if m.reinvestment_rate is not None else "n/a"
        roic = f"{m.roic:.1%}" if m.roic is not None else "n/a"
        print(
            f"{m.fiscal_year:<6} "
            f"{m.revenues/scale:>11,.0f} "
            f"{m.ebit/scale:>10,.0f} "
            f"{m.nopat/scale:>10,.0f} "
            f"{m.net_capex/scale:>10,.0f} "
            f"{m.delta_ncwc/scale:>10,.0f} "
            f"{m.reinvestment/scale:>10,.0f} "
            f"{m.fcff/scale:>10,.0f} "
            f"{rr:>8} "
            f"{roic:>7}"
        )

    avg_g = (
        f"{summary['avg_revenue_growth']:.1%}"
        if summary.get("avg_revenue_growth") is not None
        else "n/a"
    )
    agg_rr = (
        f"{summary['aggregate_reinvestment_rate']:.1%}"
        if summary.get("aggregate_reinvestment_rate") is not None
        else "n/a"
    )
    avg_roic = (
        f"{summary['avg_roic']:.1%}" if summary.get("avg_roic") is not None else "n/a"
    )
    print("-" * 86)
    print(
        f"Medias {len(metrics)}Y -> "
        f"Cre.Ingresos: {avg_g} | "
        f"Margen Op: {summary['avg_operating_margin']:.1%} | "
        f"Impuestos: {summary['avg_effective_tax_rate']:.1%} | "
        f"Reinv.Agregada: {agg_rr} | "
        f"ROIC: {avg_roic}"
    )


def print_dcf_section(
    ticker: str,
    fiscal_year: int,
    inputs: CompanyInputs,
    params: ValuationParams,
    res,
    shares_source: str,
    scale: float,
    unit_label: str,
    suffix: str,
) -> None:
    print(f"\n=== 2. VALORACIÓN DCF (Base: {ticker} FY{fiscal_year}, en {unit_label}) ===")
    print(
        f"Supuestos -> g={params.g_growth:.2%} | Reinv={params.reinv_rate:.2%} | "
        f"WACC_ini={params.wacc_growth:.2%} | WACC_est={params.wacc_stable:.2%} | "
        f"g_est={params.g_stable:.2%} | Reinv_est={params.stable_reinvestment_rate:.2%} | "
        f"Años={params.years}"
    )
    print(f"\n{'Año':<6} {'NOPAT':>14} {'Reinv':>14} {'FCFF':>14} {'VA(FCFF)':>15}")
    print("-" * 67)
    for p in res.projections:
        print(
            f"Año {p.year:<2} {p.nopat/scale:>14,.1f} {p.reinvestment/scale:>14,.1f} "
            f"{p.fcff/scale:>14,.1f} {p.pv_fcff/scale:>15,.1f}"
        )
    print("-" * 67)
    print(
        f"Año {params.years + 1:<2} {res.terminal_nopat/scale:>14,.1f} "
        f"{(res.terminal_nopat - res.terminal_fcff)/scale:>14,.1f} "
        f"{res.terminal_fcff/scale:>14,.1f} {'(Perpetuidad)':>15}"
    )

    tv_weight = res.pv_terminal_value / res.operating_value if res.operating_value else 0.0
    print("\nPuente al valor por acción (HOY):")
    print(
        f"  VA Flujos explícitos (años 1..{params.years}):  "
        f"${res.pv_explicit_fcff/scale:>13,.1f}{suffix}"
    )
    print(
        f"  VA Valor residual (VR=${res.terminal_value/scale:,.1f}{suffix}): "
        f"${res.pv_terminal_value/scale:>13,.1f}{suffix}  ({tv_weight:.1%} del operativo)"
    )
    print("  ------------------------------------------------------------")
    print(f"  Valor activos operativos:         ${res.operating_value/scale:>13,.1f}{suffix}")
    print(f"  + Tesorería total:                ${inputs.total_cash/scale:>13,.1f}{suffix}")
    if inputs.long_term_investments:
        print(
            f"  + Inversiones negociables LP:     "
            f"${inputs.long_term_investments/scale:>13,.1f}{suffix}"
        )
    print(f"  - Deuda financiera total:         ${inputs.total_debt/scale:>13,.1f}{suffix}")
    print(f"  - Opciones equipo gestor:         ${inputs.stock_options_value/scale:>13,.1f}{suffix}")
    print("  ------------------------------------------------------------")
    print(f"  Valor fondos propios (HOY):       ${res.equity_value/scale:>13,.1f}{suffix}")
    print(f"  ÷ Acciones ({shares_source}): {inputs.shares_outstanding/scale:>13,.2f}{suffix}")
    print(f"  => VALOR INTRÍNSECO POR ACCIÓN:   ${res.value_per_share:>13,.2f}")
def print_sensitivity_section(inputs: CompanyInputs, params: ValuationParams) -> None:
    wacc_steps = [
        round(params.wacc_growth + d, 4) for d in (-0.015, -0.0075, 0.0, 0.0075, 0.015)
    ]
    g_steps = [round(params.g_growth + d, 4) for d in (-0.04, -0.02, 0.0, 0.02, 0.04)]
    grid = sensitivity_2d(
        inputs,
        params,
        row_param="wacc_growth",
        row_values=wacc_steps,
        col_param="g_growth",
        col_values=g_steps,
    )

    print("\n=== 3. MATRIZ DE SENSIBILIDAD: WACC inicial (filas) vs Crecimiento g (columnas) ===")
    header = f"{'WACC / g':<10}" + "".join(f"{g:>10.1%}" for g in g_steps)
    print(header)
    print("-" * len(header))
    for w, row in zip(wacc_steps, grid):
        marker = "*" if abs(w - params.wacc_growth) < 1e-9 else " "
        line = f"{w:>7.2%}{marker}  " + "".join(f"{f'${val:,.2f}':>10}" for val in row)
        print(line)


def print_reverse_dcf_section(
    inputs: CompanyInputs, params: ValuationParams, res, market_price: float
) -> None:
    upside = (res.value_per_share / market_price) - 1.0
    verdict = "INFRAVALORADA" if upside > 0 else "SOBREVALORADA"

    print(f"\n=== 4. COMPARACIÓN DE MERCADO Y REVERSE DCF (Precio actual: ${market_price:,.2f}) ===")
    print(f"  Valor intrínseco estimado: ${res.value_per_share:,.2f}  ({upside:+.1%} -> {verdict})")
    try:
        implied_g = reverse_dcf_growth(inputs, params, market_price=market_price)
        print(
            f"  Crecimiento implícito (g años 1..{params.years}) para justificar "
            f"${market_price:,.2f}: {implied_g:.2%}/año"
        )
    except ValueError as exc:
        print(f"  Reverse DCF fuera de rango: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Valoración DCF completa (Damodaran) desde SEC EDGAR companyfacts."
    )
    parser.add_argument("ticker", help="Ticker de la empresa (ej. NKE, AAPL, MMM)")
    parser.add_argument("--history", type=int, default=5, help="Años históricos de FCFF (defecto: 5)")
    parser.add_argument("--g", type=float, default=0.06, help="Crecimiento anual NOPAT años 1..N (defecto: 0.06)")
    parser.add_argument("--reinv", type=float, default=0.25, help="Tasa de reinversión años 1..N (defecto: 0.25)")
    parser.add_argument("--wacc", type=float, default=0.085, help="WACC fase crecimiento (defecto: 0.085)")
    parser.add_argument("--wacc-stable", type=float, default=0.070, help="WACC fase estable (defecto: 0.070)")
    parser.add_argument("--g-stable", type=float, default=0.03, help="Crecimiento perpetuo (defecto: 0.03)")
    parser.add_argument("--years", type=int, default=5, help="Años de fase explícita (defecto: 5)")
    parser.add_argument("--price", type=float, default=None, help="Precio actual de mercado para potencial y Reverse DCF")
    parser.add_argument(
        "--roic-stable",
        type=float,
        default=None,
        help="ROIC perpetuo para calcular reinversión estable (defecto: igual a wacc-stable)",
    )
    parser.add_argument(
        "--unit",
        choices=["auto", "K", "M", "B", "USD"],
        default="auto",
        help="Unidad de visualización: auto (<$1B usa K, >=$1B usa M), K, M, B o USD",
    )
    parser.add_argument(
        "--options",
        type=str,
        default="0",
        help="Valor de opciones empleados con sufijo (ej. 450K, 1216M; defecto: 0)",
    )
    parser.add_argument(
        "--base-nopat",
        type=str,
        default=None,
        help="Sobrescribe NOPAT base con sufijo (ej. 2500K, 4500M)",
    )
    args = parser.parse_args()

    ticker = args.ticker.upper().strip()
    facts_path = download_companyfacts(ticker)
    companyfacts = json.loads(facts_path.read_text(encoding="utf-8"))

    metrics = extract_historical_metrics(companyfacts, ticker=ticker, last_n=args.history)
    if not metrics:
        raise SystemExit(f"No se pudieron calcular métricas históricas para {ticker}.")

    summary = summarize_history(metrics)
    latest = metrics[-1]
    latest_bs = parse_balance_sheet(companyfacts, ticker=ticker, fiscal_year=latest.fiscal_year)

    scale, unit_label, suffix = resolve_display_unit(args.unit, latest.revenues)
    options_usd = parse_money_amount(args.options)
    base_nopat = (
        parse_money_amount(args.base_nopat)
        if args.base_nopat is not None
        else latest.nopat
    )

    shares_info = extract_shares_outstanding(
        companyfacts,
        ticker=ticker,
        fiscal_year=latest.fiscal_year,
        accn=latest_bs.accession_number,
        period_end=latest.period_end,
        prefer_diluted=(options_usd == 0.0),
    )

    inputs = CompanyInputs(
        base_nopat=base_nopat,
        total_cash=latest.total_cash,
        long_term_investments=latest.long_term_investments,
        total_debt=latest.total_debt,
        shares_outstanding=shares_info.shares,
        stock_options_value=options_usd,
    )
    if (
        latest.reinvestment_rate is not None
        and args.reinv is not None
        and latest.reinvestment_rate > args.reinv
    ):
        alert_message(
            f"Selected reinvestment rate ({args.reinv:.1%}) is lower than "
            f"latest reinvestment rate ({latest.reinvestment_rate:.1%})."
        )
    params = ValuationParams(
        g_growth=args.g,
        reinv_rate=args.reinv,
        wacc_growth=args.wacc,
        wacc_stable=args.wacc_stable,
        g_stable=args.g_stable,
        years=args.years,
        stable_roic=args.roic_stable,
    )

    res = run_dcf(inputs, params)

    print_historical_section(metrics, summary, scale, unit_label)
    print_dcf_section(
        ticker,
        latest.fiscal_year,
        inputs,
        params,
        res,
        shares_info.source,
        scale,
        unit_label,
        suffix,
    )
    print_sensitivity_section(inputs, params)
    if args.price is not None:
        print_reverse_dcf_section(inputs, params, res, args.price)

if __name__ == "__main__":
    main()