# fingod

A Python command-line tool for valuing US-listed companies using **Discounted Cash Flow (DCF)** analysis following **Aswath Damodaran's methodology**, powered directly by official **SEC EDGAR 10-K** filings (`companyfacts.json`).

---

## Key Features

* **Direct SEC EDGAR ingestion:** Downloads and caches `companyfacts.json` locally under `filings/<TICKER>/`.
* **Historical FCFF & business quality:** Computes revenues, EBIT, NOPAT, Net CapEx, change in non-cash working capital ($\Delta$NCWC), reinvestment rate, FCFF, and ROIC across recent fiscal years.
* **Two-stage DCF engine:** Configurable explicit growth phase (`N` years) plus a terminal value with stable reinvestment tied to stable ROIC ($g_{\text{stable}} / \text{ROIC}_{\text{stable}}$).
* **Full equity bridge:** Operating Value `+ Total Cash` `+ Long-Term Investments` `- Total Debt` `- Employee Stock Options` `÷ Shares`.
* **Sensitivity matrix & Reverse DCF:** Automatic WACC vs. growth (`g`) sensitivity table, plus optional implied growth analysis against the current market price (`--price`).
* **Smart display units & money suffixes:** Flexible scaling (`auto`, `K`, `M`, `B`, `USD`) and shorthand monetary inputs (`450K`, `107.4M`, `1.2B`).
* **Real-world XBRL safeguards:**
  * Automatic fallback derivation for `pretax_income` (summing Domestic + Foreign EBT, or `NetIncome + TaxExpense`) when a consolidated tag is missing (e.g., `MCD`).
  * Fallback `EBIT` derivation from `GrossProfit - OpEx/SG&A` when `OperatingIncomeLoss` is not directly reported (e.g., `NKE`).
  * Automatic detection and correction of `1,000x` or `1,000,000x` share-count scaling errors in XBRL filings by cross-checking against 10-K cover-page shares (`dei`) or `NetIncome / EPS` (e.g., `MCD`).
  * Console warning for potential double-counted dilution when `--options` is combined with diluted share counts (common in dual-class companies like `DUOL`).

---

## Requirements & Installation

* **Python 3.10+**

```bash
git clone https://github.com/raul94a/fingod
cd fingod
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

> **SEC EDGAR Note:** The SEC API requires a valid `User-Agent` header (app name and contact email) configured in the download module.

---

## Quick Start

```bash
# Standard valuation (mature business with a durable terminal moat)
python -m src.valuate MCD --g 0.045 --reinv 0.15 --wacc 0.070 --wacc-stable 0.065 --roic-stable 0.30

# Force display units in thousands ($K)
python -m src.valuate ADBE --unit K --g 0.08 --reinv 0.15 --wacc 0.09 --wacc-stable 0.08 --roic-stable 0.30

# Override base NOPAT (e.g., normalize a one-off tax benefit) and run Reverse DCF
python -m src.valuate DUOL --base-nopat 107.4M --g 0.25 --reinv 0.10 --wacc 0.10 --wacc-stable 0.08 --roic-stable 0.25 --price 320

# Explicitly deduct employee stock options value
python -m src.valuate NKE --g 0.06 --reinv 0.20 --wacc 0.085 --wacc-stable 0.075 --options 450M
```

---

## CLI Reference

```bash
python -m src.valuate <TICKER> [options]
```

| Argument | Type | Default | Description |
| :--- | :---: | :---: | :--- |
| `ticker` | `str` | *(required)* | US stock ticker symbol (e.g., `AAPL`, `MCD`, `DUOL`, `NKE`). |
| `--history` | `int` | `5` | Number of historical fiscal years displayed in the FCFF table. |
| `--g` | `float` | `0.06` | Annual NOPAT growth rate during the explicit phase (`0.06` = 6%). |
| `--reinv` | `float` | `0.25` | Reinvestment rate as a fraction of NOPAT during years `1..N`. |
| `--wacc` | `float` | `0.085` | Weighted Average Cost of Capital during the explicit growth phase. |
| `--wacc-stable` | `float` | `0.070` | WACC in the stable (terminal) phase. |
| `--g-stable` | `float` | `0.03` | Perpetual growth rate from year `N+1` onward. |
| `--roic-stable` | `float` | `= wacc-stable` | Stable-phase ROIC used to compute terminal reinvestment ($g_{\text{stable}} / \text{ROIC}_{\text{stable}}$). |
| `--years` | `int` | `5` | Length of the explicit projection period in years. |
| `--base-nopat` | `str` | *(auto)* | Override Year 0 NOPAT using a suffixed amount (e.g., `2500K`, `107.4M`). |
| `--options` | `str` | `"0"` | Economic value of employee stock options with suffix (e.g., `450K`, `150M`). |
| `--price` | `float` | `None` | Current market price per share; enables upside/downside and Reverse DCF. |
| `--unit` | `choice` | `auto` | Display unit: `auto` (uses `K` below $1B, `M` at or above $1B), `K`, `M`, `B`, or `USD`. |

---

## Valuation Methodology

`fingod` values the core operating business first (*Operating / Enterprise Value*) before bridging to equity value per share:

1. **NOPAT (Net Operating Profit After Tax, unlevered):**
   $$\text{NOPAT} = \text{EBIT} \times (1 - t_{\text{effective}})$$
2. **Free Cash Flow to the Firm (FCFF):**
   $$\text{FCFF}_t = \text{NOPAT}_t \times (1 - \text{Reinv}_t)$$
3. **Terminal Value at Year $N$ (Gordon Growth with consistent reinvestment):**
   $$\text{Reinv}_{\text{stable}} = \frac{g_{\text{stable}}}{\text{ROIC}_{\text{stable}}}, \qquad \text{TV}_N = \frac{\text{NOPAT}_{N+1} \times (1 - \text{Reinv}_{\text{stable}})}{\text{WACC}_{\text{stable}} - g_{\text{stable}}}$$
4. **Equity Value per Share Bridge:**
   $$\text{Intrinsic Value per Share} = \frac{\text{PV}(\text{FCFF}_{1..N}) + \text{PV}(\text{TV}_N) + \text{Cash} + \text{LT Investments} - \text{Debt} - \text{Options}}{\text{Shares}}$$

---

## Practical Sanity Checks

* **Always compare `NOPAT` against `EBIT` in the base year:** Companies emerging from prior losses can release deferred tax valuation allowances, creating negative effective tax rates that push NOPAT above EBIT (as seen in `DUOL` FY2025). When this occurs, normalize the base year with `--base-nopat` using a realistic marginal tax rate (e.g., `EBIT × 0.79`).
* **Avoid double-counting dilution:**
  * When `--options > 0`, `fingod` prioritizes **basic** share counts (10-K cover page or weighted-average basic).
  * In dual-class companies (`Class A` + `Class B`), SEC `companyfacts.json` strips dimensional facts, often leaving only **diluted** shares. If you see the diluted-share `[WARN]`, keep `--options 0`.
* **Economic consistency:** Respect $g = \text{Reinv} \times \text{ROIC}$, and never set `--g-stable` above long-run nominal economic growth or `--wacc-stable`.

---

## Project Structure

```text
fingod/
├── src/
│   ├── valuate.py                # Main CLI, formatting, and console output
│   ├── parsers/
│   │   ├── income_statement.py   # 10-K income statement parser + XBRL fallbacks
│   │   ├── balance_sheet.py      # Balance sheet, cash, LT investments, and debt
│   │   └── ...                   # Cash flow statement and share count parsers
│   └── engine/
│       ├── historical.py         # Historical FCFF, NCWC, and ROIC calculations
│       └── dcf.py                # DCF engine, sensitivity matrix, and Reverse DCF
├── filings/                      # Local cache of SEC companyfacts.json by ticker
├── tests/                        # Unit and regression test suite
└── README.md
```

---

## Running Tests

Run the full test suite from the project root:

```bash
python -m pytest -v
```

Useful variants during development:

```bash
# Run a specific test file
python -m pytest tests/test_aapl_long_term_investments.py -v

# Filter by keyword and stop on first failure
python -m pytest -k "dcf" -x -v
```

---

## Roadmap

- [ ] Automatic guardrails and warnings for anomalous effective tax rates (negative or extreme) in NOPAT.
- [ ] **TTM module** parsing recent `10-Q` filings instead of relying solely on the latest `10-K`.
- [ ] Automated **WACC calculator** (CAPM + synthetic credit rating via interest coverage).
- [ ] Revenue-growth and target-operating-margin projection mode for young high-growth companies.
- [ ] Operating lease liabilities audit (`OperatingLeaseLiability`) as part of total financial debt.

---

## Disclaimer

This project is intended strictly for educational and quantitative research purposes. Financial figures are parsed from SEC EDGAR XBRL filings, which may contain tagging errors or non-uniform accounting classifications. Nothing produced by `fingod` constitutes investment or financial advice.


# Examples

## PG

```sh
python -m src.valuate PG --g 0.077 --reinv 0.21 --wacc 0.09 --g-stable 0.032 --years 5
```