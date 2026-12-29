from dataclasses import dataclass, field
from src.alert.alert import alert_message
from datetime import date
from pathlib import Path
from typing import Any
import json



INCOME_TAG_MAP: dict[str, list[str]] = {
    "revenues": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "cost_of_revenue": [
        "CostOfGoodsAndServicesSold",
        "CostOfRevenue",
        "CostOfGoodsSold",
    ],
    "gross_profit": [
        "GrossProfit",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "operating_expenses": [
        "OperatingExpenses",
    ],
    "sga_expense": [
        "SellingGeneralAndAdministrativeExpense",
    ],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
    ],
    "pretax_income_domestic": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    ],
    "pretax_income_foreign": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign",
    ],
    "tax_expense": [
        "IncomeTaxExpenseBenefit",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
    ],
}

ANCHOR_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "NetIncomeLoss",
)


@dataclass(frozen=True)
class IncomeStatement:
    ticker: str
    fiscal_year: int
    period_start: str
    period_end: str
    accession_number: str
    revenues: float
    cost_of_revenue: float
    gross_profit: float
    operating_income: float  # EBIT
    pretax_income: float
    tax_expense: float
    net_income: float
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def gross_margin(self) -> float:
        return self.gross_profit / self.revenues if self.revenues else 0.0

    @property
    def operating_margin(self) -> float:
        return self.operating_income / self.revenues if self.revenues else 0.0

    @property
    def net_margin(self) -> float:
        return self.net_income / self.revenues if self.revenues else 0.0

    @property
    def effective_tax_rate(self) -> float:
        """Tasa fiscal efectiva acotada = Impuestos / Beneficio antes de impuestos."""
        if self.pretax_income <= 0:
            return 0.0

        raw_rate = self.tax_expense / self.pretax_income

        if raw_rate < 0.0:
            alert_message(
                f"Tasa fiscal negativa ({raw_rate:.1%}) en {self.ticker} FY{self.fiscal_year}; "
                "acotada a 0.0%. Revisa si conviene normalizar con --base-nopat."
            )
            return 0.0

        if raw_rate > 0.50:
            alert_message(
                f"Tasa fiscal atípica ({raw_rate:.1%}) en {self.ticker} FY{self.fiscal_year}; "
                "acotada a 50.0%. Revisa cargos fiscales puntuales o usa --base-nopat."
            )
            return 0.50

        return raw_rate

    @property
    def nopat(self) -> float:
        """Resultado operativo después de impuestos = EBIT * (1 - tasa fiscal efectiva)."""
        return self.operating_income * (1.0 - self.effective_tax_rate)


def _get_usd_facts(companyfacts: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    return (
        companyfacts.get("facts", {})
        .get("us-gaap", {})
        .get(tag, {})
        .get("units", {})
        .get("USD", [])
    )


def _is_annual_duration(fact: dict[str, Any]) -> bool:
    """Filtra únicamente hechos de flujo anual (~330 a 385 días, tolerando 52/53 semanas)."""
    start = fact.get("start")
    end = fact.get("end")
    if not start or not end:
        return False
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    return 330 <= days <= 385


def _get_anchor_facts(companyfacts: dict[str, Any]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for tag in ANCHOR_TAGS:
        facts = [
            f
            for f in _get_usd_facts(companyfacts, tag)
            if f.get("form") == "10-K" and _is_annual_duration(f)
        ]
        collected.extend(facts)
    return collected


def _resolve_10k_income_anchor(
    companyfacts: dict[str, Any], fiscal_year: int
) -> tuple[str, str, str]:
    """Localiza (accession_number, period_start, period_end) del 10-K del año fiscal pedido."""
    anchor_facts = _get_anchor_facts(companyfacts)
    if not anchor_facts:
        raise ValueError("No se encontraron hechos anuales de resultados en informes 10-K.")

    # 1) Búsqueda principal por fy == fiscal_year y fp == 'FY'
    by_fy = [f for f in anchor_facts if f.get("fy") == fiscal_year and f.get("fp") == "FY"]
    if by_fy:
        latest_accn = max(by_fy, key=lambda f: f.get("filed", ""))["accn"]
        # Dentro del 10-K vienen 3 años comparativos: cogemos el periodo con fecha 'end' mayor
        in_filing = [f for f in by_fy if f.get("accn") == latest_accn]
        chosen = max(in_filing, key=lambda f: f["end"])
        return latest_accn, chosen["start"], chosen["end"]

    # 2) Fallback por el año de la fecha de cierre 'end'
    by_end_year = [f for f in anchor_facts if f["end"].startswith(f"{fiscal_year}-")]
    if by_end_year:
        chosen = max(by_end_year, key=lambda f: (f["end"], f.get("filed", "")))
        return chosen["accn"], chosen["start"], chosen["end"]

    raise ValueError(f"No se encontró un estado de resultados 10-K para FY{fiscal_year}.")


def _extract_annual_duration(
    companyfacts: dict[str, Any],
    candidate_tags: list[str],
    accn: str,
    period_end: str,
) -> tuple[float | None, str | None]:
    """Extrae un dato de flujo anual (~12 meses) para ese 10-K y fecha de cierre."""
    for tag in candidate_tags:
        facts = [f for f in _get_usd_facts(companyfacts, tag) if _is_annual_duration(f)]

        # Coincidencia estricta: mismo 10-K y misma fecha de cierre
        exact = [f for f in facts if f.get("accn") == accn and f.get("end") == period_end]
        if exact:
            return float(exact[-1]["val"]), tag

        # Fallback: misma fecha de cierre reportada en otro 10-K (comparativo posterior)
        same_end = [
            f for f in facts if f.get("form") == "10-K" and f.get("end") == period_end
        ]
        if same_end:
            latest = max(same_end, key=lambda f: f.get("filed", ""))
            return float(latest["val"]), f"{tag} (fallback {latest['accn']})"

    return None, None


def parse_income_statement(
    companyfacts: dict[str, Any],
    ticker: str,
    fiscal_year: int,
) -> IncomeStatement:
    """Parsea la cuenta de resultados (estado de operaciones) de un 10-K."""
    accn, period_start, period_end = _resolve_10k_income_anchor(companyfacts, fiscal_year)
    values: dict[str, float] = {}
    sources: dict[str, str] = {}

    for field_name in ("revenues", "tax_expense", "net_income"):
        val, tag = _extract_annual_duration(
            companyfacts, INCOME_TAG_MAP[field_name], accn, period_end
        )
        if val is None or tag is None:
            raise ValueError(
                f"Falta '{field_name}' para {ticker} FY{fiscal_year} ({period_end}, {accn})."
            )
        values[field_name] = val
        sources[field_name] = tag

    # Pretax income (EBT): etiqueta directa -> doméstico + extranjero -> NetIncome + TaxExpense
    ebt_val, ebt_tag = _extract_annual_duration(
        companyfacts, INCOME_TAG_MAP["pretax_income"], accn, period_end
    )
    if ebt_val is not None and ebt_tag is not None:
        values["pretax_income"] = ebt_val
        sources["pretax_income"] = ebt_tag
    else:
        dom_val, dom_tag = _extract_annual_duration(
            companyfacts, INCOME_TAG_MAP["pretax_income_domestic"], accn, period_end
        )
        for_val, for_tag = _extract_annual_duration(
            companyfacts, INCOME_TAG_MAP["pretax_income_foreign"], accn, period_end
        )
        if (
            dom_val is not None
            and dom_tag is not None
            and for_val is not None
            and for_tag is not None
        ):
            values["pretax_income"] = dom_val + for_val
            sources["pretax_income"] = f"calculated: {dom_tag} + {for_tag}"
        else:
            values["pretax_income"] = values["net_income"] + values["tax_expense"]
            sources["pretax_income"] = "calculated: net_income + tax_expense"

    # Cost of revenue y Gross profit (se derivan mutuamente si falta uno)
    cor_val, cor_tag = _extract_annual_duration(
        companyfacts, INCOME_TAG_MAP["cost_of_revenue"], accn, period_end
    )
    gp_val, gp_tag = _extract_annual_duration(
        companyfacts, INCOME_TAG_MAP["gross_profit"], accn, period_end
    )

    if cor_val is not None and cor_tag is not None:
        values["cost_of_revenue"] = cor_val
        sources["cost_of_revenue"] = cor_tag
    if gp_val is not None and gp_tag is not None:
        values["gross_profit"] = gp_val
        sources["gross_profit"] = gp_tag

    if "gross_profit" not in values and "cost_of_revenue" in values:
        values["gross_profit"] = values["revenues"] - values["cost_of_revenue"]
        sources["gross_profit"] = "calculated: revenues - cost_of_revenue"
    elif "cost_of_revenue" not in values and "gross_profit" in values:
        values["cost_of_revenue"] = values["revenues"] - values["gross_profit"]
        sources["cost_of_revenue"] = "calculated: revenues - gross_profit"

    # Operating income (EBIT): directo si existe; si no (caso Nike), GrossProfit - OpEx/SG&A
    ebit_val, ebit_tag = _extract_annual_duration(
        companyfacts, INCOME_TAG_MAP["operating_income"], accn, period_end
    )
    if ebit_val is not None and ebit_tag is not None:
        values["operating_income"] = ebit_val
        sources["operating_income"] = ebit_tag
        # Franquicias/servicios (ej. MCD) a veces no reportan COGS ni GrossProfit
        if "gross_profit" not in values and "cost_of_revenue" not in values:
            values["cost_of_revenue"] = 0.0
            values["gross_profit"] = 0.0
            sources["cost_of_revenue"] = "not_reported"
            sources["gross_profit"] = "not_reported"
    else:
        if "gross_profit" not in values:
            raise ValueError(
                f"Faltan 'cost_of_revenue' y 'gross_profit' para {ticker} FY{fiscal_year}."
            )
        opex_val, opex_tag = _extract_annual_duration(
            companyfacts, INCOME_TAG_MAP["operating_expenses"], accn, period_end
        )
        if opex_val is not None and opex_tag is not None:
            values["operating_income"] = values["gross_profit"] - opex_val
            sources["operating_income"] = f"calculated: gross_profit - {opex_tag}"
        else:
            sga_val, sga_tag = _extract_annual_duration(
                companyfacts, INCOME_TAG_MAP["sga_expense"], accn, period_end
            )
            if sga_val is None or sga_tag is None:
                raise ValueError(
                    f"No se pudo determinar EBIT para {ticker} FY{fiscal_year}."
                )
            values["operating_income"] = values["gross_profit"] - sga_val
            sources["operating_income"] = f"calculated: gross_profit - {sga_tag}"

    return IncomeStatement(
        ticker=ticker.upper().strip(),
        fiscal_year=fiscal_year,
        period_start=period_start,
        period_end=period_end,
        accession_number=accn,
        revenues=values["revenues"],
        cost_of_revenue=values["cost_of_revenue"],
        gross_profit=values["gross_profit"],
        operating_income=values["operating_income"],
        pretax_income=values["pretax_income"],
        tax_expense=values["tax_expense"],
        net_income=values["net_income"],
        sources=sources,
    )


def parse_income_statement_from_file(
    path: Path, ticker: str, fiscal_year: int
) -> IncomeStatement:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_income_statement(data, ticker=ticker, fiscal_year=fiscal_year)


def list_available_10k_income_years(companyfacts: dict[str, Any]) -> list[int]:
    """Devuelve ordenados los años fiscales con cuenta de resultados 10-K disponible."""
    years = {
        f["fy"]
        for f in _get_anchor_facts(companyfacts)
        if f.get("fp") == "FY" and isinstance(f.get("fy"), int)
    }
    return sorted(years)


def parse_income_statement_history(
    companyfacts: dict[str, Any],
    ticker: str,
    last_n: int | None = 5,
) -> list[IncomeStatement]:
    """Parsea los últimos N años fiscales de resultados (o todos si last_n=None)."""
    years = list_available_10k_income_years(companyfacts)
    if last_n is not None:
        years = years[-last_n:]

    history: list[IncomeStatement] = []
    for fy in years:
        try:
            history.append(
                parse_income_statement(companyfacts, ticker=ticker, fiscal_year=fy)
            )
        except ValueError as exc:
            print(f"[WARN] {ticker} FY{fy} omitido: {exc}")
    return history