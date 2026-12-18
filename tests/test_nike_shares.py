import json
import pytest

from src.downloader import download_companyfacts
from src.parsers.balance_sheet import parse_balance_sheet
from src.parsers.shares import extract_shares_outstanding


@pytest.fixture(scope="module")
def nike_companyfacts():
    facts_path = download_companyfacts("NKE")
    return json.loads(facts_path.read_text(encoding="utf-8"))


def test_nike_fy2026_shares_extraction(nike_companyfacts):
    bs = parse_balance_sheet(nike_companyfacts, ticker="NKE", fiscal_year=2026)

    diluted = extract_shares_outstanding(
        nike_companyfacts,
        ticker="NKE",
        fiscal_year=2026,
        accn=bs.accession_number,
        period_end=bs.period_end,
        prefer_diluted=True,
    )
    point_in_time = extract_shares_outstanding(
        nike_companyfacts,
        ticker="NKE",
        fiscal_year=2026,
        accn=bs.accession_number,
        period_end=bs.period_end,
        prefer_diluted=False,
    )

    print(
        f"\n[NKE FY2026 SHARES] "
        f"diluted={diluted.shares/1e6:,.1f}M ({diluted.source}, as_of={diluted.as_of}) | "
        f"point_in_time={point_in_time.shares/1e6:,.1f}M ({point_in_time.source}, as_of={point_in_time.as_of})"
    )

    # Descarta lecturas parciales de una sola clase de acciones (Clase A ~300M)
    assert 1_000_000_000 < diluted.shares < 2_000_000_000
    assert 1_000_000_000 < point_in_time.shares < 2_000_000_000