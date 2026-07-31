"""Turn raw XBRL company facts into aligned, period-by-period statements."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .concepts import INSTANT, PERIOD_ANCHOR_TAGS, STATEMENTS_BY_KEY, LineItem

ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
QUARTERLY_FORMS = {"10-Q", "10-Q/A"} | ANNUAL_FORMS

ANNUAL_DAYS = (340, 400)  # 52/53-week fiscal years land in here
QUARTERLY_DAYS = (80, 100)

UNIT_PREFERENCE = {
    "currency": ("USD",),
    "per_share": ("USD/shares",),
    "shares": ("shares",),
}


@dataclass(frozen=True)
class Period:
    label: str
    end: date
    start: date | None
    days: int | None

    @property
    def end_str(self) -> str:
        return self.end.isoformat()


@dataclass
class Cell:
    value: float
    unit: str
    tag: str
    form: str
    filed: str
    accession: str


def _parse(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _usgaap(facts: dict) -> dict:
    return facts.get("facts", {}).get("us-gaap", {})


def _iter_unit_facts(tag_data: dict, kind: str):
    """Yield (unit, fact) pairs for the units that suit this line item's kind."""
    units = tag_data.get("units", {})
    preferred = UNIT_PREFERENCE.get(kind, ("USD",))
    ordered = [u for u in preferred if u in units] or list(units)
    for unit in ordered:
        for fact in units[unit]:
            yield unit, fact


def _duration_days(fact: dict) -> int | None:
    if "start" not in fact or "end" not in fact:
        return None
    return (_parse(fact["end"]) - _parse(fact["start"])).days


def discover_periods(facts: dict, *, annual: bool = True, limit: int = 5) -> list[Period]:
    """Find the company's fiscal period boundaries from its own filed durations.

    Fiscal-year labelling is taken from the *earliest* 10-K that reported a
    period, since that is the filing in which the period was the current year;
    comparatives in later filings carry the later filing's fiscal year.
    """
    tags = _usgaap(facts)
    low, high = ANNUAL_DAYS if annual else QUARTERLY_DAYS
    forms = ANNUAL_FORMS if annual else QUARTERLY_FORMS

    # end date -> {"start": date, "days": int, "label_from": (filed, fy, fp)}
    found: dict[date, dict] = {}
    for tag in PERIOD_ANCHOR_TAGS:
        if tag not in tags:
            continue
        for _unit, fact in _iter_unit_facts(tags[tag], "currency"):
            days = _duration_days(fact)
            if days is None or not low <= days <= high:
                continue
            if fact.get("form", "").upper() not in forms:
                continue
            end = _parse(fact["end"])
            entry = found.setdefault(
                end, {"start": _parse(fact["start"]), "days": days, "label_from": None}
            )
            filed = fact.get("filed", "9999-99-99")
            current = entry["label_from"]
            if current is None or filed < current[0]:
                entry["label_from"] = (filed, fact.get("fy"), fact.get("fp"))

    periods = []
    for end in sorted(found, reverse=True)[:limit]:
        entry = found[end]
        _filed, fy, fp = entry["label_from"] or (None, None, None)
        year = fy or end.year
        if annual:
            label = f"FY{year}"
        else:
            label = f"{fy or end.year} {fp}" if fp and fp != "FY" else f"{year} Q4"
        periods.append(
            Period(label=label, end=end, start=entry["start"], days=entry["days"])
        )
    return periods


def _matches(fact: dict, period: Period, period_type: str, annual: bool) -> bool:
    if "end" not in fact:
        return False
    if _parse(fact["end"]) != period.end:
        return False
    if period_type == INSTANT:
        return "start" not in fact
    days = _duration_days(fact)
    if days is None:
        return False
    low, high = ANNUAL_DAYS if annual else QUARTERLY_DAYS
    return low <= days <= high


def _best(candidates: list[tuple[str, dict]]) -> tuple[str, dict]:
    """Prefer the most recently filed figure, which reflects any restatement."""
    return max(
        candidates,
        key=lambda pair: (
            pair[1].get("filed", ""),
            pair[1].get("form", "").upper() in ANNUAL_FORMS,
        ),
    )


def extract(facts: dict, item: LineItem, periods: list[Period], *,
            annual: bool = True) -> dict[str, Cell]:
    """Resolve one line item across periods, walking the tag fallback chain."""
    tags = _usgaap(facts)
    out: dict[str, Cell] = {}

    for tag in item.tags:
        if tag not in tags:
            continue
        remaining = [p for p in periods if p.label not in out]
        if not remaining:
            break
        by_period: dict[str, list[tuple[str, dict]]] = {}
        for unit, fact in _iter_unit_facts(tags[tag], item.kind):
            for period in remaining:
                if _matches(fact, period, item.period_type, annual):
                    by_period.setdefault(period.label, []).append((unit, fact))
        for label, candidates in by_period.items():
            unit, fact = _best(candidates)
            value = float(fact["val"])
            out[label] = Cell(
                value=-value if item.negate else value,
                unit=unit,
                tag=tag,
                form=fact.get("form", ""),
                filed=fact.get("filed", ""),
                accession=fact.get("accn", ""),
            )
    return out


def build_statement(facts: dict, statement_key: str, periods: list[Period], *,
                    annual: bool = True) -> list[tuple[LineItem, dict[str, Cell]]]:
    statement = STATEMENTS_BY_KEY[statement_key]
    rows = []
    for item in statement.items:
        rows.append((item, extract(facts, item, periods, annual=annual)))
    return rows


def _value(rows: dict[str, dict[str, Cell]], key: str, label: str) -> float | None:
    cell = rows.get(key, {}).get(label)
    return cell.value if cell else None


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or not denominator:
        return None
    return numerator / denominator


def compute_metrics(facts: dict, periods: list[Period], *,
                    annual: bool = True) -> list[tuple[str, str, dict[str, float]]]:
    """Derived metrics. Returns (label, kind, {period_label: value}) rows.

    `kind` is "percent", "ratio" or "currency" and drives formatting.
    """
    needed = {}
    for statement_key in ("income", "balance", "cashflow"):
        for item, cells in build_statement(facts, statement_key, periods, annual=annual):
            needed[item.key] = cells

    labels = [p.label for p in periods]
    rows: list[tuple[str, str, dict[str, float]]] = []

    def add(label: str, kind: str, fn) -> None:
        values = {}
        for period_label in labels:
            result = fn(period_label)
            if result is not None:
                values[period_label] = result
        if values:
            rows.append((label, kind, values))

    get = lambda key, label: _value(needed, key, label)  # noqa: E731

    def gross_profit(label):
        gp = get("gross_profit", label)
        if gp is not None:
            return gp
        revenue, cost = get("revenue", label), get("cost_of_revenue", label)
        return revenue - cost if revenue is not None and cost is not None else None

    def free_cash_flow(label):
        ocf, capex = get("operating_cf", label), get("capex", label)
        if ocf is None:
            return None
        return ocf + (capex or 0.0)  # capex is stored negated (an outflow)

    add("Gross margin", "percent",
        lambda p: _ratio(gross_profit(p), get("revenue", p)))
    add("Operating margin", "percent",
        lambda p: _ratio(get("operating_income", p), get("revenue", p)))
    add("Net margin", "percent",
        lambda p: _ratio(get("net_income", p), get("revenue", p)))
    add("Effective tax rate", "percent",
        lambda p: _ratio(get("tax", p), get("pretax_income", p)))
    add("Free cash flow", "currency", free_cash_flow)
    add("FCF margin", "percent",
        lambda p: _ratio(free_cash_flow(p), get("revenue", p)))
    add("Return on equity", "percent",
        lambda p: _ratio(get("net_income", p), get("equity", p)))
    add("Return on assets", "percent",
        lambda p: _ratio(get("net_income", p), get("total_assets", p)))
    add("Current ratio", "ratio",
        lambda p: _ratio(get("current_assets", p), get("current_liabilities", p)))
    add("Debt / equity", "ratio",
        lambda p: _ratio(get("long_term_debt", p), get("equity", p)))
    add("R&D as % of revenue", "percent",
        lambda p: _ratio(get("rnd", p), get("revenue", p)))

    def growth(key):
        def fn(label):
            index = labels.index(label)
            if index + 1 >= len(labels):
                return None
            current, prior = get(key, label), get(key, labels[index + 1])
            if current is None or not prior:
                return None
            return (current - prior) / abs(prior)
        return fn

    add("Revenue growth YoY", "percent", growth("revenue"))
    add("Net income growth YoY", "percent", growth("net_income"))

    return rows


def available_tags(facts: dict, *, search: str | None = None) -> list[dict]:
    """Every us-gaap concept the company has filed, for deciding what else to pull."""
    out = []
    for tag, data in _usgaap(facts).items():
        if search and search.lower() not in tag.lower() and \
                search.lower() not in (data.get("label") or "").lower():
            continue
        count = sum(len(v) for v in data.get("units", {}).values())
        out.append(
            {
                "tag": tag,
                "label": data.get("label") or tag,
                "units": list(data.get("units", {})),
                "facts": count,
            }
        )
    return sorted(out, key=lambda row: row["tag"])


def tag_series(facts: dict, tag: str, *, annual_only: bool = False) -> list[dict]:
    """Raw time series for one XBRL tag, newest first."""
    data = _usgaap(facts).get(tag)
    if data is None:
        return []
    rows = []
    for unit, values in data.get("units", {}).items():
        for fact in values:
            if annual_only:
                days = _duration_days(fact)
                is_annual_duration = days is not None and \
                    ANNUAL_DAYS[0] <= days <= ANNUAL_DAYS[1]
                if not (is_annual_duration or "start" not in fact):
                    continue
                if fact.get("form", "").upper() not in ANNUAL_FORMS:
                    continue
            rows.append(
                {
                    "start": fact.get("start"),
                    "end": fact["end"],
                    "value": fact["val"],
                    "unit": unit,
                    "form": fact.get("form", ""),
                    "filed": fact.get("filed", ""),
                    "frame": fact.get("frame"),
                }
            )
    return sorted(rows, key=lambda r: (r["end"], r["filed"]), reverse=True)
