"""Canonical statement line items mapped to US-GAAP XBRL tags.

Companies tag the same economic concept differently, and the same company
changes tags between years (Apple reported `Revenues` through FY2018 and
`RevenueFromContractWithCustomerExcludingAssessedTax` afterwards). Each line
item therefore carries an ordered list of candidate tags: the first tag that
has a value for a given period wins.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DURATION = "duration"  # measured over a period (revenue, cash flow)
INSTANT = "instant"  # measured at a point in time (balance sheet)


@dataclass(frozen=True)
class LineItem:
    key: str
    label: str
    tags: tuple[str, ...]
    period_type: str = DURATION
    kind: str = "currency"  # currency | shares | per_share
    indent: int = 0
    negate: bool = False  # flip sign so outflows read as positive costs


@dataclass
class Statement:
    key: str
    title: str
    items: list[LineItem] = field(default_factory=list)


INCOME_STATEMENT = Statement(
    "income",
    "Income Statement",
    [
        LineItem("revenue", "Revenue", (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "TotalRevenuesAndOtherIncome",
        )),
        LineItem("cost_of_revenue", "Cost of revenue", (
            "CostOfRevenue",
            "CostOfGoodsAndServicesSold",
            "CostOfGoodsSold",
            "CostOfServices",
        ), indent=1),
        LineItem("gross_profit", "Gross profit", ("GrossProfit",)),
        LineItem("rnd", "R&D", ("ResearchAndDevelopmentExpense",), indent=1),
        LineItem("sgna", "SG&A", (
            "SellingGeneralAndAdministrativeExpense",
            "GeneralAndAdministrativeExpense",
        ), indent=1),
        LineItem("opex", "Total operating expenses", (
            "OperatingExpenses",
            "CostsAndExpenses",
        ), indent=1),
        LineItem("operating_income", "Operating income", ("OperatingIncomeLoss",)),
        LineItem("interest_expense", "Interest expense", (
            "InterestExpense",
            "InterestExpenseNonoperating",
            "InterestIncomeExpenseNet",
        ), indent=1),
        LineItem("pretax_income", "Pre-tax income", (
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    )),
        LineItem("tax", "Income tax", ("IncomeTaxExpenseBenefit",), indent=1),
        LineItem("net_income", "Net income", ("NetIncomeLoss", "ProfitLoss")),
        LineItem("eps_basic", "EPS (basic)", ("EarningsPerShareBasic",),
                 kind="per_share"),
        LineItem("eps_diluted", "EPS (diluted)", ("EarningsPerShareDiluted",),
                 kind="per_share"),
        LineItem("shares_diluted", "Diluted shares", (
            "WeightedAverageNumberOfDilutedSharesOutstanding",
        ), kind="shares"),
    ],
)

BALANCE_SHEET = Statement(
    "balance",
    "Balance Sheet",
    [
        LineItem("cash", "Cash & equivalents", (
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        ), INSTANT),
        LineItem("short_term_investments", "Short-term investments", (
            "ShortTermInvestments",
            "MarketableSecuritiesCurrent",
            "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        ), INSTANT, indent=1),
        LineItem("receivables", "Accounts receivable", (
            "AccountsReceivableNetCurrent",
            "ReceivablesNetCurrent",
        ), INSTANT, indent=1),
        LineItem("inventory", "Inventory", ("InventoryNet",), INSTANT, indent=1),
        LineItem("current_assets", "Total current assets", ("AssetsCurrent",), INSTANT),
        LineItem("ppe", "Property, plant & equipment", (
            "PropertyPlantAndEquipmentNet",
        ), INSTANT, indent=1),
        LineItem("goodwill", "Goodwill", ("Goodwill",), INSTANT, indent=1),
        LineItem("intangibles", "Intangibles (ex-goodwill)", (
            "IntangibleAssetsNetExcludingGoodwill",
            "FiniteLivedIntangibleAssetsNet",
        ), INSTANT, indent=1),
        LineItem("total_assets", "Total assets", ("Assets",), INSTANT),
        LineItem("accounts_payable", "Accounts payable", (
            "AccountsPayableCurrent",
            "AccountsPayableAndAccruedLiabilitiesCurrent",
        ), INSTANT, indent=1),
        LineItem("current_liabilities", "Total current liabilities", (
            "LiabilitiesCurrent",
        ), INSTANT),
        LineItem("long_term_debt", "Long-term debt", (
            "LongTermDebtNoncurrent",
            "LongTermDebt",
            "LongTermDebtAndCapitalLeaseObligations",
        ), INSTANT, indent=1),
        LineItem("total_liabilities", "Total liabilities", ("Liabilities",), INSTANT),
        LineItem("equity", "Shareholders' equity", (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ), INSTANT),
        LineItem("shares_outstanding", "Shares outstanding", (
            "CommonStockSharesOutstanding",
            "CommonStockSharesIssued",
        ), INSTANT, kind="shares"),
    ],
)

CASH_FLOW = Statement(
    "cashflow",
    "Cash Flow Statement",
    [
        LineItem("operating_cf", "Cash from operations", (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        )),
        LineItem("depreciation", "Depreciation & amortisation", (
            "DepreciationDepletionAndAmortization",
            "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization",
            "Depreciation",
        ), indent=1),
        LineItem("stock_comp", "Stock-based compensation", (
            "ShareBasedCompensation",
            "AllocatedShareBasedCompensationExpense",
        ), indent=1),
        LineItem("capex", "Capital expenditure", (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ), indent=1, negate=True),
        LineItem("investing_cf", "Cash from investing", (
            "NetCashProvidedByUsedInInvestingActivities",
            "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
        )),
        LineItem("buybacks", "Share repurchases", (
            "PaymentsForRepurchaseOfCommonStock",
        ), indent=1, negate=True),
        LineItem("dividends", "Dividends paid", (
            "PaymentsOfDividendsCommonStock",
            "PaymentsOfDividends",
        ), indent=1, negate=True),
        LineItem("financing_cf", "Cash from financing", (
            "NetCashProvidedByUsedInFinancingActivities",
            "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
        )),
    ],
)

STATEMENTS = [INCOME_STATEMENT, BALANCE_SHEET, CASH_FLOW]
STATEMENTS_BY_KEY = {s.key: s for s in STATEMENTS}

# Duration tags used to discover a company's fiscal period boundaries.
PERIOD_ANCHOR_TAGS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "NetIncomeLoss",
    "ProfitLoss",
    "NetCashProvidedByUsedInOperatingActivities",
    "OperatingIncomeLoss",
    "CostsAndExpenses",
)
