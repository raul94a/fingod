from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
import json


CASH_FLOW_TAG_MAP: dict[str, list[str]] = {
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "investing_cash_flow": [
        "NetCashProvidedByUsedInInvestingActivities",
        "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
    ],
    "financing_cash_flow": [
        "NetCashProvidedByUsedInFinancingActivities",
        "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
    ],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets",
    ],
}

CF_ANCHOR_TAGS = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)


@dataclass(frozen=True)
class CashFlowStatement:
    ticker: str
    fiscal_year: int
    period_start: str
    period_end: str
    accession_number: str
    operating_cash_flow: float
    investing_cash_flow: float
    financing_cash_flow: float
    depreciation_amortization: float  # siempre positivo
    capex: float                      # siempre positivo (salida de caja)
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def net_capex(self) -> float:
        """Gasto neto en capital (Damodaran) = CapEx - D&A."""
        return self.capex - self.depreciation_amortization

    @property
    def free_cash_flow(self) -> float:
        """Flujo de caja libre clásico = CFO - CapEx."""
        return self.operating_cash_flow - self.capex


def _get_usd_facts(companyfacts: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    return (
        companyfacts.get("facts", {})
        .get("us-gaap", {})
        .get(tag, {})
        .get("units", {})
        .get("USD", [])
    )


def _is_annual_duration(fact: dict[str, Any]) -> bool:
    start = fact.get("start")
    end = fact.get("end")
    if not start or not end:
        return False
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    return 330 <= days <= 385


def _get_cf_anchor_facts(companyfacts: dict[str, Any]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for tag in CF_ANCHOR_TAGS:
        facts = [
            f
            for f in _get_usd_facts(companyfacts, tag)
            if f.get("form") == "10-K" and _is_annual_duration(f)
        ]
        collected.extend(facts)
    return collected


def _resolve_10k_cf_anchor(
    companyfacts: dict[str, Any], fiscal_year: int
) -> tuple[str, str, str]:
    anchor_facts = _get_cf_anchor_facts(companyfacts)
    if not anchor_facts:
        raise ValueError("No se encontraron hechos anuales de flujos de efectivo en 10-K.")

    by_fy = [f for f in anchor_facts if f.get("fy") == fiscal_year and f.get("fp") == "FY"]
    if by_fy:
        latest_accn = max(by_fy, key=lambda f: f.get("filed", ""))["accn"]
        in_filing = [f for f in by_fy if f.get("accn") == latest_accn]
        chosen = max(in_filing, key=lambda f: f["end"])
        return latest_accn, chosen["start"], chosen["end"]

    by_end_year = [f for f in anchor_facts if f["end"].startswith(f"{fiscal_year}-")]
    if by_end_year:
        chosen = max(by_end_year, key=lambda f: (f["end"], f.get("filed", "")))
        return chosen["accn"], chosen["start"], chosen["end"]

    raise ValueError(f"No se encontró un estado de flujos de efectivo 10-K para FY{fiscal_year}.")


def _extract_annual_duration(
    companyfacts: dict[str, Any],
    candidate_tags: list[str],
    accn: str,
    period_end: str,
) -> tuple[float | None, str | None]:
    for tag in candidate_tags:
        facts = [f for f in _get_usd_facts(companyfacts, tag) if _is_annual_duration(f)]

        exact = [f for f in facts if f.get("accn") == accn and f.get("end") == period_end]
        if exact:
            return float(exact[-1]["val"]), tag

        same_end = [
            f for f in facts if f.get("form") == "10-K" and f.get("end") == period_end
        ]
        if same_end:
            latest = max(same_end, key=lambda f: f.get("filed", ""))
            return float(latest["val"]), f"{tag} (fallback {latest['accn']})"

    return None, None


def parse_cash_flow(
    companyfacts: dict[str, Any],
    ticker: str,
    fiscal_year: int,
) -> CashFlowStatement:
    """Parsea el estado de flujos de efectivo de un 10-K."""
    accn, period_start, period_end = _resolve_10k_cf_anchor(companyfacts, fiscal_year)
    values: dict[str, float] = {}
    sources: dict[str, str] = {}

    for field_name in (
        "operating_cash_flow",
        "investing_cash_flow",
        "financing_cash_flow",
        "depreciation_amortization",
        "capex",
    ):
        val, tag = _extract_annual_duration(
            companyfacts, CASH_FLOW_TAG_MAP[field_name], accn, period_end
        )
        if val is None or tag is None:
            raise ValueError(
                f"Falta '{field_name}' para {ticker} FY{fiscal_year} ({period_end}, {accn})."
            )
        values[field_name] = val
        sources[field_name] = tag

    return CashFlowStatement(
        ticker=ticker.upper().strip(),
        fiscal_year=fiscal_year,
        period_start=period_start,
        period_end=period_end,
        accession_number=accn,
        operating_cash_flow=values["operating_cash_flow"],
        investing_cash_flow=values["investing_cash_flow"],
        financing_cash_flow=values["financing_cash_flow"],
        depreciation_amortization=abs(values["depreciation_amortization"]),
        capex=abs(values["capex"]),
        sources=sources,
    )


def parse_cash_flow_from_file(
    path: Path, ticker: str, fiscal_year: int
) -> CashFlowStatement:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_cash_flow(data, ticker=ticker, fiscal_year=fiscal_year)


def list_available_10k_cf_years(companyfacts: dict[str, Any]) -> list[int]:
    years = {
        f["fy"]
        for f in _get_cf_anchor_facts(companyfacts)
        if f.get("fp") == "FY" and isinstance(f.get("fy"), int)
    }
    return sorted(years)


def parse_cash_flow_history(
    companyfacts: dict[str, Any],
    ticker: str,
    last_n: int | None = 5,
) -> list[CashFlowStatement]:
    years = list_available_10k_cf_years(companyfacts)
    if last_n is not None:
        years = years[-last_n:]

    history: list[CashFlowStatement] = []
    for fy in years:
        try:
            history.append(parse_cash_flow(companyfacts, ticker=ticker, fiscal_year=fy))
        except ValueError as exc:
            print(f"[WARN] {ticker} FY{fy} omitido: {exc}")
    return history