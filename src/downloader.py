import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

import requests
from openpyxl import Workbook

# La SEC exige identificar tu app y un correo real en el User-Agent
USER_AGENT = "DCFValuationTool tu_email@ejemplo.com"
BASE_DIR = Path("filings")
TICKERS_CACHE = BASE_DIR / "_company_tickers.json"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})


def sec_get(url: str) -> requests.Response:
    """Petición a la SEC respetando el límite de 10 req/s."""
    time.sleep(0.15)
    resp = SESSION.get(url, timeout=30)
    resp.raise_for_status()
    return resp


def get_cik(ticker: str) -> str:
    """Resuelve un ticker (ej. 'NKE') a su CIK de 10 dígitos con ceros a la izquierda."""
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    if not TICKERS_CACHE.exists():
        data = sec_get("https://www.sec.gov/files/company_tickers.json").json()
        TICKERS_CACHE.write_text(json.dumps(data), encoding="utf-8")
    else:
        data = json.loads(TICKERS_CACHE.read_text(encoding="utf-8"))

    target = ticker.upper().strip()
    for entry in data.values():
        if entry["ticker"].upper() == target:
            return str(entry["cik_str"]).zfill(10)

    raise ValueError(f"Ticker '{ticker}' no encontrado en la SEC.")


def infer_period_label(form: str, report_date_str: str, fye_mmdd: str | None) -> str:
    """Genera etiquetas tipo '2026_10K' o '2026_Q1'..'2026_Q3' según el año fiscal real."""
    if not report_date_str:
        return f"unknown_{form.replace('-', '')}"

    y, m, d = map(int, report_date_str.split("-"))
    rd = date(y, m, d)
    aligned = rd - timedelta(days=7) if rd.day <= 6 else rd

    if form == "10-K":
        return f"{aligned.year}_10K"

    if fye_mmdd and len(fye_mmdd) == 4 and fye_mmdd.isdigit():
        fye_month = int(fye_mmdd[:2])
        months_since_fye = (aligned.month - fye_month) % 12 or 12
        quarter = max(1, min(4, round(months_since_fye / 3)))
        fiscal_year = aligned.year + 1 if aligned.month > fye_month else aligned.year
        return f"{fiscal_year}_Q{quarter}"

    quarter = (aligned.month - 1) // 3 + 1
    return f"{aligned.year}_Q{quarter}"


def _safe_int(value: str | None, default: int = 1) -> int:
    try:
        return max(1, int(value)) if value else default
    except ValueError:
        return default


def parse_cell_value(text: str):
    """Convierte valores financieros ('$ 48,000', '(1,234)', '18.5%') a números reales."""
    if not text or text in {"—", "-", "–"}:
        return text
    s = text.replace("$", "").replace(",", "").strip()
    is_pct = s.endswith("%")
    if is_pct:
        s = s[:-1].strip()
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    try:
        val = float(s)
        if neg:
            val = -val
        if is_pct:
            return val / 100.0
        return int(val) if val.is_integer() else val
    except ValueError:
        return text


class ReportTableParser(HTMLParser):
    """Extrae <table class='report'> de un R*.htm respetando colspan y rowspan."""

    def __init__(self):
        super().__init__()
        self.in_report_table = False
        self.table_depth = 0
        self.in_cell = False
        self.cell_text: list[str] = []
        self.cell_colspan = 1
        self.cell_rowspan = 1
        self.current_row: list[tuple[str, int, int]] = []
        self.raw_rows: list[list[tuple[str, int, int]]] = []

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == "table":
            classes = attrs_dict.get("class", "").split()
            if not self.in_report_table and "report" in classes:
                self.in_report_table = True
                self.table_depth = 1
            elif self.in_report_table:
                self.table_depth += 1
        elif self.in_report_table and self.table_depth == 1:
            if tag == "tr":
                self.current_row = []
            elif tag in {"th", "td"}:
                self.in_cell = True
                self.cell_text = []
                self.cell_colspan = _safe_int(attrs_dict.get("colspan"))
                self.cell_rowspan = _safe_int(attrs_dict.get("rowspan"))

    def handle_data(self, data):
        if self.in_cell:
            self.cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "table" and self.in_report_table:
            self.table_depth -= 1
            if self.table_depth == 0:
                self.in_report_table = False
        elif self.in_report_table and self.table_depth == 1:
            if tag in {"th", "td"} and self.in_cell:
                text = " ".join("".join(self.cell_text).split())
                self.current_row.append((text, self.cell_colspan, self.cell_rowspan))
                self.in_cell = False
            elif tag == "tr" and self.current_row:
                self.raw_rows.append(self.current_row)
                self.current_row = []

    def to_grid(self) -> list[list]:
        grid: list[list] = []
        occupied: dict[tuple[int, int], bool] = {}
        for r_idx, row in enumerate(self.raw_rows):
            out_row: list = []
            c_idx = 0
            for text, colspan, rowspan in row:
                while occupied.get((r_idx, c_idx)):
                    out_row.append("")
                    c_idx += 1
                out_row.append(parse_cell_value(text))
                for dr in range(rowspan):
                    for dc in range(colspan):
                        if dr > 0 or dc > 0:
                            occupied[(r_idx + dr, c_idx + dc)] = True
                if colspan > 1:
                    out_row.extend([""] * (colspan - 1))
                c_idx += colspan
            if any(v != "" for v in out_row):
                grid.append(out_row)
        return grid


def sanitize_sheet_name(name: str, used: set[str]) -> str:
    """Limpia el título para cumplir las reglas de pestañas de Excel (máx. 31 chars)."""
    clean = re.sub(r"[\[\]:*?/\\]", "", name).strip() or "Sheet"
    base = clean[:31]
    candidate = base
    i = 2
    while candidate.lower() in used:
        suffix = f"_{i}"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        i += 1
    used.add(candidate.lower())
    return candidate


def build_xlsx_from_summary(
    cik_num: int, acc_clean: str, dest: Path, include_all_sheets: bool = False
) -> int:
    """
    Plan B: lee FilingSummary.xml y construye el .xlsx descargando las tablas R*.htm.
    Por defecto incluye solo Cover + Statements (rápido y limpio para valoración).
    """
    base_url = f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}"
    summary_resp = sec_get(f"{base_url}/FilingSummary.xml")
    root = ET.fromstring(summary_resp.content)

    selected: list[tuple[str, str]] = []
    fallback: list[tuple[str, str]] = []

    for rep in root.findall(".//Report"):
        html_file = (rep.findtext("HtmlFileName") or "").strip()
        short_name = (rep.findtext("ShortName") or "").strip()
        category = (rep.findtext("MenuCategory") or "").strip()
        if not html_file or short_name.lower() == "all reports":
            continue
        fallback.append((short_name or html_file, html_file))
        if include_all_sheets or category in {"Cover", "Statements"}:
            selected.append((short_name or html_file, html_file))

    reports_to_fetch = selected or fallback[:10]
    if not reports_to_fetch:
        raise ValueError("FilingSummary.xml no contiene tablas R*.htm descargables.")

    wb = Workbook()
    wb.remove(wb.active)
    used_names: set[str] = set()

    for short_name, html_file in reports_to_fetch:
        r_resp = sec_get(f"{base_url}/{html_file}")
        parser = ReportTableParser()
        parser.feed(r_resp.text)
        grid = parser.to_grid()
        if not grid:
            continue
        ws = wb.create_sheet(title=sanitize_sheet_name(short_name, used_names))
        for row in grid:
            ws.append(row)

    if not wb.sheetnames:
        raise ValueError("No se pudo extraer ninguna tabla del informe.")

    wb.save(dest)
    return len(wb.sheetnames)


def download_filings(
    ticker: str,
    form_type: str = "ALL",
    limit: int = 4,
    include_all_sheets: bool = False,
) -> list[Path]:
    """
    Descarga los N últimos 10-K / 10-Q en filings/{TICKER}/{YEAR}_{PERIOD}.xlsx.
    Usa Financial_Report.xlsx si existe; si da 404, reconstruye el XLSX desde FilingSummary.xml.
    """
    ticker = ticker.upper().strip()
    cik_padded = get_cik(ticker)
    cik_num = int(cik_padded)

    subs_url = f"https://data.sec.gov/submissions/CIK{cik_padded}.json"
    subs = sec_get(subs_url).json()
    fye_mmdd = subs.get("fiscalYearEnd")
    recent = subs["filings"]["recent"]

    allowed_forms = {"10-K", "10-Q"} if form_type.upper() == "ALL" else {form_type.upper()}
    out_dir = BASE_DIR / ticker
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_files: list[Path] = []
    seen_labels: set[str] = set()

    for form, acc_num, report_date in zip(
        recent["form"], recent["accessionNumber"], recent["reportDate"]
    ):
        if form not in allowed_forms:
            continue

        label = infer_period_label(form, report_date, fye_mmdd)
        if label in seen_labels:
            label = f"{label}_{report_date}"
        seen_labels.add(label)

        dest = out_dir / f"{label}.xlsx"
        if dest.exists():
            print(f"[CACHE]  {dest}")
            saved_files.append(dest)
        else:
            acc_clean = acc_num.replace("-", "")
            xlsx_url = (
                f"https://www.sec.gov/Archives/edgar/data/"
                f"{cik_num}/{acc_clean}/Financial_Report.xlsx"
            )
            try:
                resp = sec_get(xlsx_url)
                dest.write_bytes(resp.content)
                print(f"[OK]     {dest}  (Financial_Report.xlsx | {report_date})")
                saved_files.append(dest)
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    try:
                        n_sheets = build_xlsx_from_summary(
                            cik_num, acc_clean, dest, include_all_sheets=include_all_sheets
                        )
                        print(
                            f"[OK-XML] {dest}  ({n_sheets} pestañas desde FilingSummary.xml | {report_date})"
                        )
                        saved_files.append(dest)
                    except Exception as fallback_exc:
                        print(f"[SKIP]   {label} ({acc_num}) -> {fallback_exc}")
                else:
                    code = exc.response.status_code if exc.response is not None else "ERR"
                    print(f"[SKIP]   {label} ({acc_num}) -> {code}")

        if len(saved_files) >= limit:
            break

    return saved_files

def download_companyfacts(ticker: str, force: bool = False) -> Path:
    """Descarga y cachea el JSON completo de hechos XBRL en filings/{TICKER}/companyfacts.json."""
    ticker = ticker.upper().strip()
    cik_padded = get_cik(ticker)
    out_dir = BASE_DIR / ticker
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / "companyfacts.json"

    if dest.exists() and not force:
        return dest

    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_padded}.json"
    resp = sec_get(url)
    dest.write_bytes(resp.content)
    return dest

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Descarga 10-K y 10-Q en XLSX desde la SEC.")
    parser.add_argument("ticker", help="Ticker de la empresa (ej. NKE, MMM, AAPL)")
    parser.add_argument(
        "--form",
        choices=["10-K", "10-Q", "ALL"],
        default="ALL",
        help="Tipo de informe a descargar (por defecto: ALL)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=4,
        help="Número de informes más recientes a descargar (por defecto: 4)",
    )
    parser.add_argument(
        "--all-sheets",
        action="store_true",
        help="En modo fallback XML, incluye también todas las notas (más lento)",
    )
    args = parser.parse_args()
    download_filings(
        args.ticker,
        form_type=args.form,
        limit=args.limit,
        include_all_sheets=args.all_sheets,
    )