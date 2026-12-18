from dataclasses import dataclass, replace
from datetime import date
from typing import Any


@dataclass(frozen=True)
class SharesInfo:
    ticker: str
    fiscal_year: int
    accession_number: str
    shares: float
    as_of: str
    source: str


def _get_share_facts(
    companyfacts: dict[str, Any], namespace: str, tag: str
) -> list[dict[str, Any]]:
    return (
        companyfacts.get("facts", {})
        .get(namespace, {})
        .get(tag, {})
        .get("units", {})
        .get("shares", [])
    )


def _is_annual_duration(fact: dict[str, Any]) -> bool:
    start = fact.get("start")
    end = fact.get("end")
    if not start or not end:
        return False
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    return 330 <= days <= 385


def _estimate_reference_shares(
    companyfacts: dict[str, Any],
    accn: str,
    period_end: str,
) -> float | None:
    """Devuelve una estimación fiable de acciones exactas para detectar errores de escala XBRL."""
    facts = companyfacts.get("facts", {})

    # 1) Portada del 10-K (dei:EntityCommonStockSharesOutstanding) del mismo accn
    dei_items = (
        facts.get("dei", {})
        .get("EntityCommonStockSharesOutstanding", {})
        .get("units", {})
        .get("shares", [])
    )
    dei_hits = [f for f in dei_items if f.get("accn") == accn and f.get("val", 0) > 0]
    if dei_hits:
        return float(max(dei_hits, key=lambda f: f.get("end", ""))["val"])

    # 2) Respaldo contable: |NetIncomeLoss / EarningsPerShareDiluted| anual del mismo accn y cierre
    gaap = facts.get("us-gaap", {})
    ni_items = gaap.get("NetIncomeLoss", {}).get("units", {}).get("USD", [])
    eps_items = (
        gaap.get("EarningsPerShareDiluted", {}).get("units", {}).get("USD/shares", [])
    )
    ni_hits = [
        f
        for f in ni_items
        if f.get("accn") == accn
        and f.get("end") == period_end
        and _is_annual_duration(f)
    ]
    eps_hits = [
        f
        for f in eps_items
        if f.get("accn") == accn
        and f.get("end") == period_end
        and _is_annual_duration(f)
    ]
    if ni_hits and eps_hits:
        ni_val = float(ni_hits[-1]["val"])
        eps_val = float(eps_hits[-1]["val"])
        if eps_val != 0 and ni_val * eps_val > 0:
            return abs(ni_val / eps_val)

    return None


def _fix_share_scale(
    reported_shares: float,
    reference_shares: float | None,
) -> tuple[float, int]:
    """Corrige errores de escala de 10^3 o 10^6 en etiquetas de acciones XBRL."""
    if not reference_shares or reference_shares <= 0 or reported_shares <= 0:
        return reported_shares, 1

    ratio = reference_shares / reported_shares
    for factor in (1_000, 1_000_000):
        if 0.5 * factor <= ratio <= 2.0 * factor:
            return reported_shares * factor, factor
    return reported_shares, 1


def extract_shares_outstanding(
    companyfacts: dict[str, Any],
    ticker: str,
    fiscal_year: int,
    accn: str,
    period_end: str,
    prefer_diluted: bool = False,
) -> SharesInfo:
    """Extrae el número de acciones en circulación de un 10-K (unidad: 'shares')."""
    ticker_clean = ticker.upper().strip()

    def _find_instant(namespace: str, tag: str) -> SharesInfo | None:
        facts = [
            f
            for f in _get_share_facts(companyfacts, namespace, tag)
            if "start" not in f and f.get("accn") == accn and f.get("end")
        ]
        if not facts:
            return None
        chosen = max(facts, key=lambda f: f["end"])
        return SharesInfo(
            ticker=ticker_clean,
            fiscal_year=fiscal_year,
            accession_number=accn,
            shares=float(chosen["val"]),
            as_of=chosen["end"],
            source=f"{namespace}:{tag}",
        )

    def _find_duration(tag: str) -> SharesInfo | None:
        facts = [
            f
            for f in _get_share_facts(companyfacts, "us-gaap", tag)
            if _is_annual_duration(f)
        ]
        exact = [f for f in facts if f.get("accn") == accn and f.get("end") == period_end]
        if exact:
            chosen = exact[-1]
            return SharesInfo(
                ticker=ticker_clean,
                fiscal_year=fiscal_year,
                accession_number=accn,
                shares=float(chosen["val"]),
                as_of=chosen["end"],
                source=f"us-gaap:{tag}",
            )
        same_end = [
            f for f in facts if f.get("form") == "10-K" and f.get("end") == period_end
        ]
        if same_end:
            latest = max(same_end, key=lambda f: f.get("filed", ""))
            return SharesInfo(
                ticker=ticker_clean,
                fiscal_year=fiscal_year,
                accession_number=accn,
                shares=float(latest["val"]),
                as_of=latest["end"],
                source=f"us-gaap:{tag} (fallback {latest['accn']})",
            )
        return None

    if prefer_diluted:
        order = (
            lambda: _find_duration("WeightedAverageNumberOfDilutedSharesOutstanding"),
            lambda: _find_instant("dei", "EntityCommonStockSharesOutstanding"),
            lambda: _find_instant("us-gaap", "CommonStockSharesOutstanding"),
            lambda: _find_duration("WeightedAverageNumberOfSharesOutstandingBasic"),
        )
    else:
        order = (
            lambda: _find_instant("dei", "EntityCommonStockSharesOutstanding"),
            lambda: _find_instant("us-gaap", "CommonStockSharesOutstanding"),
            lambda: _find_duration("WeightedAverageNumberOfSharesOutstandingBasic"),
            lambda: _find_duration("WeightedAverageNumberOfDilutedSharesOutstanding"),
        )

    for finder in order:
        res = finder()
        if res is not None:
            ref_shares = _estimate_reference_shares(companyfacts, accn, period_end)
            fixed_shares, scale_factor = _fix_share_scale(res.shares, ref_shares)
            if scale_factor != 1:
                print(
                    f"[WARN] {ticker_clean} FY{fiscal_year}: escala de acciones corregida "
                    f"x{scale_factor:,} ({res.shares:g} -> {fixed_shares:,.0f})"
                )
                res = replace(
                    res,
                    shares=fixed_shares,
                    source=f"{res.source} [x{scale_factor:,}]",
                )
            if not prefer_diluted and "Diluted" in res.source:
                print(
                    f"[WARN] {ticker_clean} FY{fiscal_year}: no se hallaron acciones básicas; "
                    "se usan diluidas. Si pasaste --options, podrías estar duplicando la dilución."
                )
            return res

    raise ValueError(
        f"No se encontró el número de acciones en circulación para {ticker_clean} "
        f"FY{fiscal_year} ({period_end}, {accn})."
    )