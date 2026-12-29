from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import json

from src.alert.alert import alert_message,warning_message


BALANCE_TAG_MAP: dict[str, list[str]] = {
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "Cash",
        "CashCashEquivalentsAndShortTermInvestments",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "short_term_investments": [
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "AvailableForSaleSecuritiesCurrent",
        "OtherShortTermInvestments",
    ],
    "current_assets": [
        "AssetsCurrent",
    ],
    "total_assets": [
        "Assets",
    ],
    "current_liabilities": [
        "LiabilitiesCurrent",
    ],
    "total_liabilities": [
        "Liabilities",
    ],
    "stockholders_equity": [
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "StockholdersEquity",
    ],
    # Deuda a corto: primero etiqueta agregada; si falta, suma de componentes disjuntos
    "short_term_debt_combined": [
        "DebtCurrent",
        "ShortTermDebtAndCurrentPortionOfLongTermDebt",
    ],
    "current_portion_lt_debt": [
        "LongTermDebtCurrent",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
    ],
    "notes_payable_current": [
        "NotesPayableCurrent",
        "ShortTermBorrowings",
        "CommercialPaper",
    ],
    "long_term_debt": [
        "LongTermDebtNoncurrent",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermDebt",
    ],
    "long_term_investments": [
        "MarketableSecuritiesNoncurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
        "DebtSecuritiesAvailableForSaleExcludingAccruedInterestNoncurrent",
    ],
}

COMBINED_CASH_TAGS: set[str] = {
    "CashCashEquivalentsAndShortTermInvestments",
}
RESTRICTED_CASH_TAGS: set[str] = {
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
}
TOTAL_LT_DEBT_TAGS: set[str] = {
    "LongTermDebt",
    "LongTermDebtAndCapitalLeaseObligations",
}
CURRENT_LT_DEBT_TAGS: set[str] = {
    "DebtCurrent",
    "ShortTermDebtAndCurrentPortionOfLongTermDebt",
    "LongTermDebtCurrent",
    "LongTermDebtAndCapitalLeaseObligationsCurrent",
}


@dataclass(frozen=True)
class BalanceSheet:
    ticker: str
    fiscal_year: int
    period_end: str
    accession_number: str
    cash_and_equivalents: float
    current_assets: float
    total_assets: float
    current_liabilities: float
    total_liabilities: float
    short_term_investments: float = 0.0
    long_term_investments: float = 0.0
    short_term_debt: float = 0.0
    long_term_debt: float = 0.0
    stockholders_equity: float = 0.0
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def working_capital(self) -> float:
        """Capital circulante contable = Activo corriente - Pasivo corriente."""
        return self.current_assets - self.current_liabilities

    @property
    def total_cash(self) -> float:
        """Tesorería total = Efectivo + Inversiones financieras a corto plazo."""
        return self.cash_and_equivalents + self.short_term_investments

    @property
    def total_cash_and_investments(self) -> float:
        """Liquidez total no operativa = Tesorería corriente + Valores negociables LP."""
        return self.total_cash + self.long_term_investments

    @property
    def total_debt(self) -> float:
        """Deuda financiera total = Deuda a corto plazo + Deuda a largo plazo."""
        return self.short_term_debt + self.long_term_debt

    @property
    def invested_capital(self) -> float:
        """Capital invertido = Patrimonio neto + Deuda total - Liquidez total no operativa."""
        return (
            self.stockholders_equity
            + self.total_debt
            - self.total_cash_and_investments
        )

    @property
    def non_cash_working_capital(self) -> float:
        """Capital circulante no monetario (Damodaran)."""
        return (self.current_assets - self.total_cash) - (
            self.current_liabilities - self.short_term_debt
        )


def _get_usd_facts(companyfacts: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    return (
        companyfacts.get("facts", {})
        .get("us-gaap", {})
        .get(tag, {})
        .get("units", {})
        .get("USD", [])
    )


def _has_tag(source: str, targets: set[str]) -> bool:
    """Comprueba si alguna etiqueta base en `source` (incl. sumas ' + ' y fallbacks) está en `targets`."""
    tokens = [part.strip().split(" ")[0] for part in source.split(" + ")]
    return any(tok in targets for tok in tokens)


def _resolve_10k_anchor(companyfacts: dict[str, Any], fiscal_year: int) -> tuple[str, str]:
    assets_facts = [
        f
        for f in _get_usd_facts(companyfacts, "Assets")
        if f.get("form") == "10-K" and "start" not in f and f.get("end")
    ]
    if not assets_facts:
        raise ValueError("No se encontraron hechos de 'Assets' en informes 10-K.")

    by_fy = [f for f in assets_facts if f.get("fy") == fiscal_year and f.get("fp") == "FY"]
    if by_fy:
        latest_accn = max(by_fy, key=lambda f: f.get("filed", ""))["accn"]
        period_end = max(f["end"] for f in by_fy if f.get("accn") == latest_accn)
        return latest_accn, period_end

    by_end_year = [f for f in assets_facts if f["end"].startswith(f"{fiscal_year}-")]
    if by_end_year:
        chosen = max(by_end_year, key=lambda f: (f["end"], f.get("filed", "")))
        return chosen["accn"], chosen["end"]

    raise ValueError(f"No se encontró ningún 10-K para el año fiscal {fiscal_year}.")


def _extract_instant(
    companyfacts: dict[str, Any],
    candidate_tags: list[str],
    accn: str,
    period_end: str,
) -> tuple[float | None, str | None]:
    for tag in candidate_tags:
        facts = _get_usd_facts(companyfacts, tag)

        exact = [
            f
            for f in facts
            if "start" not in f and f.get("accn") == accn and f.get("end") == period_end
        ]
        if exact:
            return float(exact[-1]["val"]), tag

        same_end = [
            f
            for f in facts
            if "start" not in f and f.get("form") == "10-K" and f.get("end") == period_end
        ]
        if same_end:
            latest = max(same_end, key=lambda f: f.get("filed", ""))
            return float(latest["val"]), f"{tag} (fallback {latest['accn']})"

    return None, None


def _extract_short_term_debt(
    companyfacts: dict[str, Any], accn: str, period_end: str
) -> tuple[float, str]:
    """Busca etiqueta agregada de deuda a corto; si no existe, suma componentes disjuntos."""
    combined_val, combined_tag = _extract_instant(
        companyfacts, BALANCE_TAG_MAP["short_term_debt_combined"], accn, period_end
    )
    if combined_val is not None and combined_tag is not None:
        return combined_val, combined_tag

    parts: list[float] = []
    tags: list[str] = []
    for key in ("current_portion_lt_debt", "notes_payable_current"):
        val, tag = _extract_instant(companyfacts, BALANCE_TAG_MAP[key], accn, period_end)
        if val is not None and tag is not None:
            parts.append(val)
            tags.append(tag)

    if parts:
        return sum(parts), " + ".join(tags)
    return 0.0, "not_reported (default 0.0)"


def check_balance_sheet_warnings(
    ticker: str,
    values: dict[str, float],
    sources: dict[str, str],
    fiscal_year: int,
) -> None:
    cash_st = values["cash_and_equivalents"] + values["short_term_investments"]
    if cash_st > values["current_assets"]:
        warning_message(
            f"Posible doble conteo en tesorería corriente para {ticker} FY{fiscal_year}: "
            f"cash_st={cash_st:,.0f} > current_assets={values['current_assets']:,.0f} "
            f"({sources['cash_and_equivalents']} / {sources['short_term_investments']})"
        )

    if _has_tag(sources["cash_and_equivalents"], RESTRICTED_CASH_TAGS):
        warning_message(
            f"Se usó etiqueta con efectivo restringido en {ticker} FY{fiscal_year}: "
            f"{sources['cash_and_equivalents']}. Revisa NCWC y caja libre del puente DCF."
        )

    if values["short_term_debt"] > values["current_liabilities"]:
        warning_message(
            f"Deuda CP superior al pasivo corriente para {ticker} FY{fiscal_year}: "
            f"st_debt={values['short_term_debt']:,.0f} > current_liab={values['current_liabilities']:,.0f} "
            f"({sources['short_term_debt']})"
        )

    if (
        values["short_term_debt"] > 0
        and _has_tag(sources["long_term_debt"], TOTAL_LT_DEBT_TAGS)
        and _has_tag(sources["short_term_debt"], CURRENT_LT_DEBT_TAGS)
    ):
        warning_message(
            f"Posible doble conteo de vencimientos corrientes en deuda de {ticker} FY{fiscal_year}: "
            f"ST='{sources['short_term_debt']}' y LT='{sources['long_term_debt']}'."
        )

    total_debt = values["short_term_debt"] + values["long_term_debt"]
    if total_debt > values["total_liabilities"]:
        warning_message(
            f"Deuda total superior al pasivo total en {ticker} FY{fiscal_year}: "
            f"total_debt={total_debt:,.0f} > total_liab={values['total_liabilities']:,.0f} "
            f"(ST='{sources['short_term_debt']}', LT='{sources['long_term_debt']}')"
        )

    if (
        values["total_assets"] > 0
        and abs(values["total_assets"] - (values["total_liabilities"] + values["stockholders_equity"]))
        / values["total_assets"]
        > 0.01
    ):
        # Suele delatar participaciones minoritarias, mezzanine equity o error de etiqueta
        warning_message(
            f"Descuadre balance >1% en {ticker} FY{fiscal_year} "
            f"({sources['total_liabilities']} / {sources['stockholders_equity']})"
        )


def parse_balance_sheet(
    companyfacts: dict[str, Any],
    ticker: str,
    fiscal_year: int,
) -> BalanceSheet:
    accn, period_end = _resolve_10k_anchor(companyfacts, fiscal_year)
    values: dict[str, float] = {}
    sources: dict[str, str] = {}

    for field_name in (
        "cash_and_equivalents",
        "current_assets",
        "total_assets",
        "current_liabilities",
    ):
        val, tag = _extract_instant(companyfacts, BALANCE_TAG_MAP[field_name], accn, period_end)
        if val is None or tag is None:
            raise ValueError(
                f"Falta '{field_name}' para {ticker} FY{fiscal_year} ({period_end}, {accn})."
            )
        values[field_name] = val
        sources[field_name] = tag

    # Total liabilities y Stockholders' equity (se derivan mutuamente si falta uno)
    liab_val, liab_tag = _extract_instant(
        companyfacts, BALANCE_TAG_MAP["total_liabilities"], accn, period_end
    )
    eq_val, eq_tag = _extract_instant(
        companyfacts, BALANCE_TAG_MAP["stockholders_equity"], accn, period_end
    )

    if liab_val is not None and liab_tag is not None:
        values["total_liabilities"] = liab_val
        sources["total_liabilities"] = liab_tag
    if eq_val is not None and eq_tag is not None:
        values["stockholders_equity"] = eq_val
        sources["stockholders_equity"] = eq_tag

    if "total_liabilities" not in values and "stockholders_equity" in values:
        values["total_liabilities"] = values["total_assets"] - values["stockholders_equity"]
        sources["total_liabilities"] = f"calculated: Assets - {sources['stockholders_equity']}"
    elif "stockholders_equity" not in values and "total_liabilities" in values:
        values["stockholders_equity"] = values["total_assets"] - values["total_liabilities"]
        sources["stockholders_equity"] = f"calculated: Assets - {sources['total_liabilities']}"
    elif "total_liabilities" not in values and "stockholders_equity" not in values:
        raise ValueError(
            f"No se encontró ni 'Liabilities' ni 'StockholdersEquity' para {ticker} FY{fiscal_year}."
        )

    # Inversiones a corto plazo (si cash_and_equivalents ya usa etiqueta combinada, no duplicar)
    if _has_tag(sources["cash_and_equivalents"], COMBINED_CASH_TAGS):
        values["short_term_investments"] = 0.0
        sources["short_term_investments"] = f"included_in ({sources['cash_and_equivalents']})"
    else:
        sti_val, sti_tag = _extract_instant(
            companyfacts, BALANCE_TAG_MAP["short_term_investments"], accn, period_end
        )
        if sti_val is not None and sti_tag is not None:
            values["short_term_investments"] = sti_val
            sources["short_term_investments"] = sti_tag
        else:
            values["short_term_investments"] = 0.0
            sources["short_term_investments"] = "not_reported (default 0.0)"

    # Inversiones negociables a largo plazo (opcional; ej. bonos no corrientes en Apple)
    lti_val, lti_tag = _extract_instant(
        companyfacts, BALANCE_TAG_MAP["long_term_investments"], accn, period_end
    )
    if lti_val is not None and lti_tag is not None:
        values["long_term_investments"] = lti_val
        sources["long_term_investments"] = lti_tag
    else:
        values["long_term_investments"] = 0.0
        sources["long_term_investments"] = "not_reported (default 0.0)"

    # Deuda a corto y largo plazo
    st_debt_val, st_debt_tag = _extract_short_term_debt(companyfacts, accn, period_end)
    values["short_term_debt"] = st_debt_val
    sources["short_term_debt"] = st_debt_tag

    lt_debt_val, lt_debt_tag = _extract_instant(
        companyfacts, BALANCE_TAG_MAP["long_term_debt"], accn, period_end
    )
    if lt_debt_val is not None and lt_debt_tag is not None:
        values["long_term_debt"] = lt_debt_val
        sources["long_term_debt"] = lt_debt_tag
    else:
        values["long_term_debt"] = 0.0
        sources["long_term_debt"] = "not_reported (default 0.0)"

    # Verificaciones de coherencia interna antes de devolver BalanceSheet
    check_balance_sheet_warnings(ticker, values, sources, fiscal_year)

    return BalanceSheet(
        ticker=ticker.upper().strip(),
        fiscal_year=fiscal_year,
        period_end=period_end,
        accession_number=accn,
        cash_and_equivalents=values["cash_and_equivalents"],
        current_assets=values["current_assets"],
        total_assets=values["total_assets"],
        current_liabilities=values["current_liabilities"],
        total_liabilities=values["total_liabilities"],
        short_term_investments=values["short_term_investments"],
        short_term_debt=values["short_term_debt"],
        long_term_debt=values["long_term_debt"],
        stockholders_equity=values["stockholders_equity"],
        long_term_investments=values["long_term_investments"],
        sources=sources,
    )


def parse_balance_sheet_from_file(path: Path, ticker: str, fiscal_year: int) -> BalanceSheet:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_balance_sheet(data, ticker=ticker, fiscal_year=fiscal_year)


def list_available_10k_years(companyfacts: dict[str, Any]) -> list[int]:
    years = {
        f["fy"]
        for f in _get_usd_facts(companyfacts, "Assets")
        if f.get("form") == "10-K"
        and "start" not in f
        and f.get("fp") == "FY"
        and isinstance(f.get("fy"), int)
    }
    return sorted(years)


def parse_balance_sheet_history(
    companyfacts: dict[str, Any],
    ticker: str,
    last_n: int | None = 5,
) -> list[BalanceSheet]:
    years = list_available_10k_years(companyfacts)
    if last_n is not None:
        years = years[-last_n:] if last_n > 0 else []

    history: list[BalanceSheet] = []
    for fy in years:
        try:
            history.append(parse_balance_sheet(companyfacts, ticker=ticker, fiscal_year=fy))
        except ValueError as exc:
            alert_message(f"{ticker} FY{fy} omitido: {exc}")
    return history