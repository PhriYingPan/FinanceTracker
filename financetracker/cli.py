"""Command-line interface for the finance tracker."""

from __future__ import annotations

import argparse
import json
import sys

from . import edgar, render
from .concepts import STATEMENTS, STATEMENTS_BY_KEY
from .statements import (
    available_tags,
    build_statement,
    compute_metrics,
    discover_periods,
    tag_series,
)

STATEMENT_CHOICES = [s.key for s in STATEMENTS] + ["metrics", "all"]
SUBCOMMANDS = {"report", "tags", "tag", "filings"}

SOURCE_NOTE = "Source: SEC EDGAR XBRL company facts (as-filed, restatements included)"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="financetracker",
        description="Pull a public company's filed financial records from SEC EDGAR.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("ticker", help="Stock ticker, e.g. AAPL")
    common.add_argument("--refresh", action="store_true",
                        help="Bypass the 24h local cache")

    report = subparsers.add_parser(
        "report", parents=[common], help="Financial statements and derived metrics"
    )
    report.add_argument("-s", "--statement", default="all", choices=STATEMENT_CHOICES,
                        help="Which statement to show (default: all)")
    report.add_argument("-n", "--periods", type=int, default=5,
                        help="Number of periods to show (default: 5)")
    report.add_argument("-q", "--quarterly", action="store_true",
                        help="Use reported quarters instead of fiscal years")
    report.add_argument("-u", "--units", default="auto",
                        choices=["auto", "raw", "thousands", "millions", "billions"],
                        help="Scale for currency values (default: auto)")
    report.add_argument("--json", action="store_true", dest="as_json",
                        help="Emit machine-readable JSON instead of tables")

    tags = subparsers.add_parser(
        "tags", parents=[common],
        help="List every XBRL concept this company files (to decide what else to pull)",
    )
    tags.add_argument("--search", help="Filter by substring of tag name or label")
    tags.add_argument("--json", action="store_true", dest="as_json")

    tag = subparsers.add_parser(
        "tag", parents=[common], help="Dump the raw time series for one XBRL tag"
    )
    tag.add_argument("name", help="XBRL tag, e.g. ResearchAndDevelopmentExpense")
    tag.add_argument("-n", "--limit", type=int, default=20)
    tag.add_argument("--annual-only", action="store_true")
    tag.add_argument("--json", action="store_true", dest="as_json")

    filings = subparsers.add_parser(
        "filings", parents=[common], help="Recent filings with links to EDGAR"
    )
    filings.add_argument("--form", action="append", dest="forms",
                         help="Filter to a form type; repeatable (e.g. --form 10-K)")
    filings.add_argument("-n", "--limit", type=int, default=20)
    filings.add_argument("--json", action="store_true", dest="as_json")

    return parser


def _company_header(company: dict) -> str:
    return f"{company['title']} ({company['ticker']}) · CIK {company['cik']}"


def cmd_report(args, company, facts) -> int:
    periods = discover_periods(
        facts, annual=not args.quarterly, limit=args.periods
    )
    if not periods:
        period_kind = "quarterly" if args.quarterly else "annual"
        print(
            f"No {period_kind} periods found for {company['ticker']}. The company "
            "may file in a taxonomy this POC does not cover yet (try "
            f"`financetracker tags {company['ticker']}`).",
            file=sys.stderr,
        )
        return 1

    keys = [k for k in STATEMENTS_BY_KEY] if args.statement in ("all",) \
        else ([] if args.statement == "metrics" else [args.statement])
    show_metrics = args.statement in ("all", "metrics")

    built = {
        key: build_statement(facts, key, periods, annual=not args.quarterly)
        for key in keys
    }
    metrics = compute_metrics(facts, periods, annual=not args.quarterly) \
        if show_metrics else []

    if args.as_json:
        payload = {
            "company": company,
            "basis": "quarterly" if args.quarterly else "annual",
            "periods": [
                {
                    "label": p.label,
                    "end": p.end_str,
                    "start": p.start.isoformat() if p.start else None,
                    "days": p.days,
                }
                for p in periods
            ],
            "statements": {
                key: {
                    item.key: {
                        "label": item.label,
                        "kind": item.kind,
                        "values": {
                            label: {
                                "value": cell.value,
                                "unit": cell.unit,
                                "tag": cell.tag,
                                "form": cell.form,
                                "filed": cell.filed,
                                "accession": cell.accession,
                            }
                            for label, cell in cells.items()
                        },
                    }
                    for item, cells in rows
                }
                for key, rows in built.items()
            },
            "metrics": {
                label: {"kind": kind, "values": values}
                for label, kind, values in metrics
            },
            "source": SOURCE_NOTE,
        }
        print(json.dumps(payload, indent=2))
        return 0

    headers = [(p.label, p.end_str) for p in periods]
    blocks = []

    for key, rows in built.items():
        currency_values = [
            cell.value
            for item, cells in rows
            for cell in cells.values()
            if item.kind == "currency"
        ]
        scale = args.units if args.units != "auto" \
            else render.choose_scale(currency_values)
        share_scale = "millions"

        table_rows = []
        for item, cells in rows:
            if not cells:
                continue
            label = ("  " * item.indent) + item.label
            row_scale = share_scale if item.kind == "shares" else scale
            table_rows.append((
                label,
                [
                    render.format_value(
                        cells[p.label].value if p.label in cells else None,
                        item.kind,
                        row_scale,
                    )
                    for p in periods
                ],
            ))
        if not table_rows:
            continue

        unit_note = render.SCALES[scale][1]
        subtitle = f"USD {unit_note}; shares in millions" if unit_note \
            else "USD; shares in millions"
        blocks.append(render.render_table(
            STATEMENTS_BY_KEY[key].title, subtitle, headers, table_rows
        ))

    if metrics:
        metric_scale = args.units if args.units != "auto" else render.choose_scale(
            [v for _l, kind, values in metrics if kind == "currency"
             for v in values.values()]
        )
        table_rows = [
            (
                label,
                [
                    render.format_value(values.get(p.label), kind, metric_scale)
                    for p in periods
                ],
            )
            for label, kind, values in metrics
        ]
        note = render.SCALES[metric_scale][1]
        blocks.append(render.render_table(
            "Key Metrics",
            f"currency in USD {note}" if note else "currency in USD",
            headers,
            table_rows,
        ))

    print(_company_header(company))
    print()
    print("\n\n".join(blocks))
    print()
    print(SOURCE_NOTE)
    return 0


def cmd_tags(args, company, facts) -> int:
    rows = available_tags(facts, search=args.search)
    if args.as_json:
        print(json.dumps({"company": company, "tags": rows}, indent=2))
        return 0

    print(_company_header(company))
    print(f"{len(rows)} concept(s)" + (f" matching '{args.search}'" if args.search else ""))
    print()
    width = min(max((len(r["tag"]) for r in rows), default=10), 70)
    for row in rows:
        units = ",".join(row["units"])
        print(f"{row['tag']:<{width}}  {row['facts']:>5} facts  {units:<12} {row['label']}")
    print()
    print(f"Pull any of these with: financetracker tag {company['ticker']} <TAG>")
    return 0


def cmd_tag(args, company, facts) -> int:
    rows = tag_series(facts, args.name, annual_only=args.annual_only)
    if not rows:
        print(
            f"{company['ticker']} has not filed '{args.name}'. "
            f"Try `financetracker tags {company['ticker']} --search <keyword>`.",
            file=sys.stderr,
        )
        return 1
    rows = rows[: args.limit]

    if args.as_json:
        print(json.dumps({"company": company, "tag": args.name, "series": rows}, indent=2))
        return 0

    print(f"{_company_header(company)} · {args.name}")
    print()
    print(f"{'period':<26} {'value':>22} {'unit':<10} {'form':<8} filed")
    print("-" * 80)
    for row in rows:
        period = f"{row['start']} to {row['end']}" if row["start"] else f"as of {row['end']}"
        value = f"{row['value']:,}" if isinstance(row["value"], (int, float)) else row["value"]
        print(f"{period:<26} {value:>22} {row['unit']:<10} {row['form']:<8} {row['filed']}")
    return 0


def cmd_filings(args, company, _facts) -> int:
    rows = edgar.recent_filings(
        company["cik"], forms=args.forms, limit=args.limit, refresh=args.refresh
    )
    if args.as_json:
        print(json.dumps({"company": company, "filings": rows}, indent=2))
        return 0

    print(_company_header(company))
    print()
    for row in rows:
        print(f"{row['filed']}  {row['form']:<10} period {row['period'] or '—':<12} {row['url']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Allow `financetracker AAPL` as shorthand for `financetracker report AAPL`.
    if argv and argv[0] not in SUBCOMMANDS and not argv[0].startswith("-"):
        argv.insert(0, "report")

    args = build_parser().parse_args(argv)

    try:
        company = edgar.resolve_ticker(args.ticker, refresh=args.refresh)
        facts = {} if args.command == "filings" else edgar.company_facts(
            company["cik"], refresh=args.refresh
        )
    except edgar.EdgarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    handler = {
        "report": cmd_report,
        "tags": cmd_tags,
        "tag": cmd_tag,
        "filings": cmd_filings,
    }[args.command]
    try:
        return handler(args, company, facts)
    except edgar.EdgarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
