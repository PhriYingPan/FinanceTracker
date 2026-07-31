"""Offline tests for the extraction logic, using synthetic XBRL fixtures.

No network access: everything here operates on hand-built companyfacts payloads
so the tricky cases (tag switches, restatements, Q4-vs-FY collisions) are
pinned down deterministically.
"""

from __future__ import annotations

import unittest

from financetracker import render
from financetracker.concepts import INCOME_STATEMENT, INSTANT, LineItem
from financetracker.statements import (
    available_tags,
    build_statement,
    compute_metrics,
    discover_periods,
    extract,
    tag_series,
)


def fact(val, *, start=None, end, form="10-K", filed="2024-11-01", fy=None, fp="FY"):
    out = {"val": val, "end": end, "form": form, "filed": filed, "fp": fp}
    if start:
        out["start"] = start
    if fy:
        out["fy"] = fy
    return out


def facts(**tags) -> dict:
    """Build a companyfacts payload: tag -> {unit: [facts]}."""
    return {
        "entityName": "Test Co",
        "facts": {
            "us-gaap": {
                tag: {"label": tag, "units": units} for tag, units in tags.items()
            }
        },
    }


ANNUAL = [
    fact(1000, start="2022-01-01", end="2022-12-31", filed="2023-02-01", fy=2022),
    fact(1200, start="2023-01-01", end="2023-12-31", filed="2024-02-01", fy=2023),
    fact(1500, start="2024-01-01", end="2024-12-31", filed="2025-02-01", fy=2024),
]


class PeriodDiscoveryTests(unittest.TestCase):
    def test_finds_annual_periods_newest_first(self):
        periods = discover_periods(facts(Revenues={"USD": ANNUAL}))
        self.assertEqual([p.label for p in periods], ["FY2024", "FY2023", "FY2022"])
        self.assertEqual(periods[0].end.isoformat(), "2024-12-31")

    def test_respects_limit(self):
        periods = discover_periods(facts(Revenues={"USD": ANNUAL}), limit=2)
        self.assertEqual([p.label for p in periods], ["FY2024", "FY2023"])

    def test_ignores_quarterly_durations_when_annual(self):
        payload = facts(Revenues={"USD": ANNUAL + [
            fact(300, start="2024-10-01", end="2024-12-31", form="10-Q",
                 filed="2025-02-01", fy=2024, fp="Q4"),
        ]})
        periods = discover_periods(payload)
        self.assertEqual([p.days for p in periods], [365, 364, 364])

    def test_fiscal_label_comes_from_earliest_filing_not_end_year(self):
        """A Jan-2025 year-end that the company itself calls FY2025 (Walmart-style)."""
        payload = facts(Revenues={"USD": [
            fact(900, start="2024-02-01", end="2025-01-31", filed="2025-03-01",
                 fy=2025),
            # Same period restated as a comparative inside the FY2026 10-K.
            fact(900, start="2024-02-01", end="2025-01-31", filed="2026-03-01",
                 fy=2026),
        ]})
        self.assertEqual(discover_periods(payload)[0].label, "FY2025")

    def test_quarterly_labels_use_reported_fiscal_quarter(self):
        payload = facts(Revenues={"USD": [
            fact(300, start="2025-01-01", end="2025-03-31", form="10-Q",
                 filed="2025-04-25", fy=2025, fp="Q1"),
            fact(320, start="2025-04-01", end="2025-06-30", form="10-Q",
                 filed="2025-07-25", fy=2025, fp="Q2"),
        ]})
        periods = discover_periods(payload, annual=False)
        self.assertEqual([p.label for p in periods], ["2025 Q2", "2025 Q1"])

    def test_no_periods_for_empty_facts(self):
        self.assertEqual(discover_periods(facts()), [])


class ExtractionTests(unittest.TestCase):
    def periods(self, payload, **kw):
        return discover_periods(payload, **kw)

    def test_tag_fallback_chain_fills_gaps(self):
        """Apple's real behaviour: an old tag retired mid-history, a new one starts."""
        payload = facts(
            Revenues={"USD": [ANNUAL[0]]},  # FY2022 only
            RevenueFromContractWithCustomerExcludingAssessedTax={
                "USD": [ANNUAL[1], ANNUAL[2]]  # FY2023, FY2024
            },
        )
        periods = self.periods(payload)
        item = INCOME_STATEMENT.items[0]
        cells = extract(payload, item, periods)

        self.assertEqual(
            {k: v.value for k, v in cells.items()},
            {"FY2024": 1500.0, "FY2023": 1200.0, "FY2022": 1000.0},
        )
        self.assertEqual(cells["FY2022"].tag, "Revenues")
        self.assertEqual(
            cells["FY2024"].tag,
            "RevenueFromContractWithCustomerExcludingAssessedTax",
        )

    def test_earlier_tag_in_chain_wins_when_both_present(self):
        payload = facts(
            RevenueFromContractWithCustomerExcludingAssessedTax={"USD": [
                fact(1500, start="2024-01-01", end="2024-12-31", filed="2025-02-01")]},
            Revenues={"USD": [
                fact(9999, start="2024-01-01", end="2024-12-31", filed="2025-02-01")]},
        )
        periods = self.periods(payload)
        cells = extract(payload, INCOME_STATEMENT.items[0], periods)
        self.assertEqual(cells["FY2024"].value, 1500.0)

    def test_restated_value_wins_over_original(self):
        payload = facts(NetIncomeLoss={"USD": [
            fact(100, start="2024-01-01", end="2024-12-31", filed="2025-02-01"),
            fact(90, start="2024-01-01", end="2024-12-31", filed="2026-02-01"),
        ]})
        periods = self.periods(payload)
        item = next(i for i in INCOME_STATEMENT.items if i.key == "net_income")
        cells = extract(payload, item, periods)
        self.assertEqual(cells["FY2024"].value, 90.0)
        self.assertEqual(cells["FY2024"].filed, "2026-02-01")

    def test_full_year_not_confused_with_q4_ending_same_day(self):
        """Both facts end 2024-12-31; only the 365-day one is the fiscal year."""
        payload = facts(Revenues={"USD": [
            fact(1500, start="2024-01-01", end="2024-12-31", filed="2025-02-01"),
            fact(400, start="2024-10-01", end="2024-12-31", filed="2025-02-01",
                 fp="Q4"),
        ]})
        periods = self.periods(payload)
        cells = extract(payload, INCOME_STATEMENT.items[0], periods)
        self.assertEqual(cells["FY2024"].value, 1500.0)

    def test_instant_facts_align_to_period_end(self):
        payload = facts(
            Revenues={"USD": ANNUAL},
            Assets={"USD": [
                fact(5000, end="2024-12-31", filed="2025-02-01"),
                fact(4000, end="2023-12-31", filed="2024-02-01"),
                fact(4500, end="2024-06-30", filed="2024-07-25", form="10-Q"),
            ]},
        )
        periods = self.periods(payload)
        item = LineItem("total_assets", "Total assets", ("Assets",), INSTANT)
        cells = extract(payload, item, periods)
        self.assertEqual(cells["FY2024"].value, 5000.0)
        self.assertEqual(cells["FY2023"].value, 4000.0)
        self.assertNotIn("FY2022", cells)  # no instant filed at that date

    def test_duration_fact_never_fills_an_instant_line(self):
        payload = facts(
            Revenues={"USD": ANNUAL},
            Assets={"USD": [fact(5000, start="2024-01-01", end="2024-12-31")]},
        )
        item = LineItem("total_assets", "Total assets", ("Assets",), INSTANT)
        self.assertEqual(extract(payload, item, self.periods(payload)), {})

    def test_capex_is_negated_as_an_outflow(self):
        payload = facts(
            Revenues={"USD": ANNUAL},
            PaymentsToAcquirePropertyPlantAndEquipment={"USD": [
                fact(200, start="2024-01-01", end="2024-12-31", filed="2025-02-01")]},
        )
        rows = dict(
            (item.key, cells)
            for item, cells in build_statement(payload, "cashflow",
                                               self.periods(payload))
        )
        self.assertEqual(rows["capex"]["FY2024"].value, -200.0)

    def test_per_share_uses_the_per_share_unit(self):
        payload = facts(
            Revenues={"USD": ANNUAL},
            EarningsPerShareDiluted={"USD/shares": [
                fact(6.11, start="2024-01-01", end="2024-12-31", filed="2025-02-01")]},
        )
        item = next(i for i in INCOME_STATEMENT.items if i.key == "eps_diluted")
        cells = extract(payload, item, self.periods(payload))
        self.assertEqual(cells["FY2024"].unit, "USD/shares")


class MetricsTests(unittest.TestCase):
    def payload(self):
        def annual(v2024, v2023):
            return {"USD": [
                fact(v2023, start="2023-01-01", end="2023-12-31", filed="2024-02-01"),
                fact(v2024, start="2024-01-01", end="2024-12-31", filed="2025-02-01"),
            ]}

        return facts(
            Revenues=annual(1000, 800),
            GrossProfit=annual(400, 300),
            OperatingIncomeLoss=annual(250, 200),
            NetIncomeLoss=annual(200, 160),
            NetCashProvidedByUsedInOperatingActivities=annual(300, 240),
            PaymentsToAcquirePropertyPlantAndEquipment=annual(100, 90),
            StockholdersEquity={"USD": [
                fact(1000, end="2024-12-31", filed="2025-02-01"),
                fact(800, end="2023-12-31", filed="2024-02-01"),
            ]},
        )

    def metrics(self):
        payload = self.payload()
        periods = discover_periods(payload)
        return {label: values for label, _kind, values in
                compute_metrics(payload, periods)}

    def test_margins(self):
        m = self.metrics()
        self.assertAlmostEqual(m["Gross margin"]["FY2024"], 0.40)
        self.assertAlmostEqual(m["Operating margin"]["FY2024"], 0.25)
        self.assertAlmostEqual(m["Net margin"]["FY2024"], 0.20)

    def test_free_cash_flow_subtracts_capex(self):
        self.assertAlmostEqual(self.metrics()["Free cash flow"]["FY2024"], 200.0)
        self.assertAlmostEqual(self.metrics()["FCF margin"]["FY2024"], 0.20)

    def test_return_on_equity(self):
        self.assertAlmostEqual(self.metrics()["Return on equity"]["FY2024"], 0.20)

    def test_growth_is_blank_for_the_oldest_period(self):
        growth = self.metrics()["Revenue growth YoY"]
        self.assertAlmostEqual(growth["FY2024"], 0.25)
        self.assertNotIn("FY2023", growth)

    def test_gross_profit_derived_when_not_tagged(self):
        payload = facts(
            Revenues={"USD": [fact(1000, start="2024-01-01", end="2024-12-31")]},
            CostOfRevenue={"USD": [fact(600, start="2024-01-01", end="2024-12-31")]},
        )
        rows = compute_metrics(payload, discover_periods(payload))
        margin = next(v for label, _k, v in rows if label == "Gross margin")
        self.assertAlmostEqual(margin["FY2024"], 0.40)

    def test_metrics_omit_rows_with_no_data(self):
        payload = facts(Revenues={"USD": ANNUAL})
        labels = [label for label, _k, _v in
                  compute_metrics(payload, discover_periods(payload))]
        self.assertNotIn("Return on equity", labels)
        self.assertIn("Revenue growth YoY", labels)

    def test_zero_denominator_does_not_raise(self):
        payload = facts(
            Revenues={"USD": [fact(0, start="2024-01-01", end="2024-12-31")]},
            NetIncomeLoss={"USD": [fact(-50, start="2024-01-01", end="2024-12-31")]},
        )
        labels = [label for label, _k, _v in
                  compute_metrics(payload, discover_periods(payload))]
        self.assertNotIn("Net margin", labels)


class DiscoveryHelperTests(unittest.TestCase):
    def test_available_tags_search_matches_tag_and_label(self):
        payload = facts(Revenues={"USD": ANNUAL}, Assets={"USD": [fact(1, end="2024-12-31")]})
        self.assertEqual([r["tag"] for r in available_tags(payload, search="reven")],
                         ["Revenues"])
        self.assertEqual(len(available_tags(payload)), 2)
        self.assertEqual(available_tags(payload, search="reven")[0]["facts"], 3)

    def test_tag_series_newest_first_and_annual_filter(self):
        payload = facts(Revenues={"USD": ANNUAL + [
            fact(300, start="2024-10-01", end="2024-12-31", form="10-Q",
                 filed="2025-02-01"),
        ]})
        self.assertEqual(tag_series(payload, "Revenues")[0]["end"], "2024-12-31")
        self.assertEqual(len(tag_series(payload, "Revenues", annual_only=True)), 3)
        self.assertEqual(tag_series(payload, "Missing"), [])


class RenderTests(unittest.TestCase):
    def test_scale_selection(self):
        self.assertEqual(render.choose_scale([4.2e11]), "billions")
        self.assertEqual(render.choose_scale([5e8]), "millions")
        self.assertEqual(render.choose_scale([2e5]), "thousands")
        self.assertEqual(render.choose_scale([12.0]), "raw")
        self.assertEqual(render.choose_scale([]), "raw")

    def test_value_formatting_by_kind(self):
        self.assertEqual(render.format_value(None, "currency", "millions"), "—")
        self.assertEqual(render.format_value(0.4213, "percent", "raw"), "42.1%")
        self.assertEqual(render.format_value(1.5, "ratio", "raw"), "1.50")
        self.assertEqual(render.format_value(6.115, "per_share", "raw"), "6.12")
        self.assertEqual(render.format_value(1.5e10, "currency", "billions"), "15.00")
        self.assertEqual(render.format_value(1.5e10, "shares", "millions"), "15,000")
        self.assertEqual(render.format_value(-9.45e9, "currency", "billions"), "-9.45")

    def test_table_has_aligned_header_and_rows(self):
        out = render.render_table(
            "Income Statement", "USD billions",
            [("FY2024", "2024-12-31"), ("FY2023", "2023-12-31")],
            [("Revenue", ["1.50", "1.20"]), ("Net income", ["0.20", "—"])],
        )
        lines = out.splitlines()
        self.assertEqual(lines[0], "Income Statement")
        self.assertIn("FY2024", lines[3])
        self.assertIn("2024-12-31", lines[4])
        self.assertTrue(lines[-1].startswith("Net income"))
        self.assertTrue(all(len(l) == len(lines[5]) for l in lines[3:6]))


if __name__ == "__main__":
    unittest.main()
