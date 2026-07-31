# FinanceTracker

Give it a ticker, get that company's filed financial records.

Data comes from the **SEC EDGAR XBRL company-facts API** — the actual numbers
companies file in their 10-K/10-Q, not a vendor's reconstruction. It's free, needs
no API key, and every figure the tool prints can be traced back to the accession
number it came from.

Standard library only. Nothing to install to try it.

```
$ python3 -m financetracker AAPL -n 4
```

```
Apple Inc. (AAPL) · CIK 0000320193

Income Statement
USD billions; shares in millions

                                FY2025      FY2024      FY2023      FY2022
                            2025-09-27  2024-09-28  2023-09-30  2022-09-24
--------------------------------------------------------------------------
Revenue                         416.16      391.04      383.29      394.33
  Cost of revenue               220.96      210.35      214.14      223.55
Gross profit                    195.20      180.68      169.15      170.78
  R&D                            34.55       31.37       29.91       26.25
Operating income                133.05      123.22      114.30      119.44
Net income                      112.01       93.74       97.00       99.80
EPS (diluted)                     7.46        6.08        6.13        6.11
...

Key Metrics
Gross margin                     46.9%       46.2%       44.1%       43.3%
Free cash flow                   98.77      108.81       99.58      111.44
Return on equity                151.9%      164.6%      156.1%      197.0%
Revenue growth YoY                6.4%        2.0%       -2.8%           —
```

## Setup

The SEC asks that requests identify you. Set this once:

```bash
export SEC_USER_AGENT="Your Name your.email@example.com"
```

It works without it, but the SEC may throttle anonymous traffic. Responses are
cached in `~/.cache/financetracker` for 24 hours (`--refresh` to bypass,
`FINANCETRACKER_CACHE` to relocate).

Optionally install it as a `financetracker` command:

```bash
pip install -e .
```

## Commands

```bash
# Full report: all three statements plus derived metrics
python3 -m financetracker AAPL

# One statement, more history
python3 -m financetracker MSFT --statement income -n 10

# Reported quarters instead of fiscal years
python3 -m financetracker NVDA -q -n 8

# Machine-readable, with the source tag/filing behind every number
python3 -m financetracker AAPL --json > aapl.json

# What else does this company file? (503 concepts for Apple)
python3 -m financetracker tags AAPL --search lease

# Raw time series for any one concept
python3 -m financetracker tag AAPL OperatingLeaseCost --annual-only

# Recent filings, with links to EDGAR
python3 -m financetracker filings AAPL --form 10-K
```

`--statement` accepts `income`, `balance`, `cashflow`, `metrics`, or `all`.

## What it currently pulls

| Statement | Lines |
|---|---|
| Income | Revenue, COGS, gross profit, R&D, SG&A, opex, operating income, interest, pre-tax, tax, net income, basic/diluted EPS, diluted shares |
| Balance sheet | Cash, short-term investments, receivables, inventory, current assets, PP&E, goodwill, intangibles, total assets, payables, current liabilities, long-term debt, total liabilities, equity, shares outstanding |
| Cash flow | Operating CF, D&A, stock comp, capex, investing CF, buybacks, dividends, financing CF |
| Derived | Gross/operating/net/FCF margin, effective tax rate, free cash flow, ROE, ROA, current ratio, debt-to-equity, R&D intensity, revenue and net income growth |

## How it handles the messy parts

XBRL is not as tidy as it looks, and most of the code here exists to deal with that:

- **Companies switch tags mid-history.** Apple reported `Revenues` through FY2018
  and `RevenueFromContractWithCustomerExcludingAssessedTax` after. Each line item
  holds an ordered chain of candidate tags; the first one with a value for a given
  period wins, so a single row stitches across the switch.
- **Fiscal years aren't calendar years.** Periods are discovered from the
  durations the company itself filed (52/53-week years included) rather than
  assumed. Walmart's year ending 2026-01-31 is labelled FY2026 — the company's own
  label, taken from the earliest 10-K that reported it, not from the end date.
- **A 10-K contains both a full year and a Q4 ending the same day.** Periods are
  matched on end date *and* duration length, so the two don't collide.
- **Numbers get restated.** The same period appears in several filings; the most
  recently filed value wins, and `--json` reports which filing each number is from.
- **Balance sheet dates are instants, not durations.** Instant facts are matched to
  fiscal period ends so the columns line up across all three statements.

## Known limitations

Worth knowing before trusting output for anything real:

- **US filers only.** Foreign issuers filing 20-F/40-F in IFRS aren't covered by the
  us-gaap tag chains, so most rows come back empty.
- **Financial-sector statements are a poor fit.** Banks and insurers don't have
  "gross profit" or "current assets". JPM's income statement renders, but half the
  rows are blank and the metrics are misleading. They need their own concept set.
- **No segment or product-level breakdown.** The company-facts API only exposes
  consolidated figures — iPhone vs Services revenue lives in dimensional facts that
  require parsing the filing itself.
- **Quarters are as-reported.** Most companies don't file a standalone Q4, so the
  quarterly view shows Q1–Q3 plus the full year; Q4 is not yet derived.
- **Line items are best-effort, not a reconciled statement.** Rows come from
  independent tags, so totals won't always foot exactly.

## Tests

```bash
python3 -m unittest discover -s tests
```

26 tests, all offline against synthetic XBRL fixtures — they pin down the tag
switching, restatement, fiscal-labelling and Q4-collision cases above.

## Layout

| File | Role |
|---|---|
| [edgar.py](financetracker/edgar.py) | HTTP client: ticker→CIK, company facts, filings, caching, throttling |
| [concepts.py](financetracker/concepts.py) | Statement definitions and the US-GAAP tag fallback chains |
| [statements.py](financetracker/statements.py) | Period discovery, fact matching, metrics |
| [render.py](financetracker/render.py) | Terminal tables and number formatting |
| [cli.py](financetracker/cli.py) | Argument parsing and command handlers |

## Possible next steps

The POC deliberately stops at the three core statements. Candidates for what to
pull next, roughly by effort:

1. **Filing text** — MD&A and risk factors from the filing HTML.
2. **Insider transactions** (Forms 3/4/5) and **institutional holdings** (13F/13D/G).
3. **Segment and geographic revenue** — needs dimensional XBRL from the raw filings.
4. **Derived Q4** — full year minus the first three quarters.
5. **Peer comparison** — same line item across several tickers, via EDGAR's
   `frames` API which returns one concept across all filers for a period.
6. **Market data** — price, market cap, and multiples (P/E, EV/EBITDA) require a
   second, non-SEC source.
7. **Bank/insurer concept sets** — so financial-sector tickers render correctly.
8. **Export** — CSV/Excel, or a small web UI over the existing JSON output.
