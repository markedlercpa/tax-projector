"""Planning input catalog: the owner, entity and ownership amounts a preparer can enter for a
plan. These are facts about the client (amounts and counts), never tax rates or limits; every
rate, limit and threshold the engine applies comes from the rate table.

scope: taxpayer (one per person or couple), entity (one per entity), owner (one per owner of
an entity, such as basis). kind: money, count, percent or flag (0 or 1).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class InputDef:
    key: str
    scope: str
    group: str
    label: str
    kind: str = "money"
    help: str = ""
    forms: tuple[str, ...] = ()  # entity scope: return forms it applies to; empty means all


TAXPAYER_INPUTS: tuple[InputDef, ...] = (
    # Investment and other income
    InputDef("interest_income", "taxpayer", "Investment income", "Taxable interest"),
    InputDef(
        "ordinary_dividends",
        "taxpayer",
        "Investment income",
        "Ordinary dividends",
        help="Total ordinary dividends, including the qualified part.",
    ),
    InputDef(
        "qualified_dividends",
        "taxpayer",
        "Investment income",
        "Qualified dividends",
        help="Part of ordinary dividends taxed at capital gain rates.",
    ),
    InputDef("st_capital_gain", "taxpayer", "Investment income", "Short-term capital gain (loss)"),
    InputDef("lt_capital_gain", "taxpayer", "Investment income", "Long-term capital gain (loss)"),
    InputDef(
        "rental_income",
        "taxpayer",
        "Investment income",
        "Net rental real estate income (loss)",
        help="Treated as passive. Real estate professional status is not modeled.",
    ),
    InputDef("other_income", "taxpayer", "Investment income", "Other ordinary income"),
    InputDef(
        "niit_excluded_gain",
        "taxpayer",
        "Investment income",
        "Gain on sale of an active business interest (excluded from NIIT)",
        help="Part of capital gain from a trade or business you materially participate in "
        "(Sec. 1411(c)(4)).",
    ),
    InputDef(
        "iso_bargain_element",
        "taxpayer",
        "Investment income",
        "Incentive stock option spread (AMT)",
        help="Exercise-date spread on ISOs held.",
    ),
    # Retirement, health
    InputDef(
        "elective_deferrals",
        "taxpayer",
        "Retirement and health",
        "401(k) elective deferrals from W-2 wages",
    ),
    InputDef(
        "self_employed_retirement",
        "taxpayer",
        "Retirement and health",
        "SEP or solo 401(k) contribution (self-employed)",
    ),
    InputDef(
        "age_50_or_over",
        "taxpayer",
        "Retirement and health",
        "Age 50 or over (catch-up)",
        kind="flag",
    ),
    InputDef(
        "se_health_insurance",
        "taxpayer",
        "Retirement and health",
        "Self-employed or 2% shareholder health insurance",
    ),
    InputDef("hsa_contribution", "taxpayer", "Retirement and health", "HSA contribution"),
    InputDef(
        "hsa_family_coverage",
        "taxpayer",
        "Retirement and health",
        "HSA family coverage",
        kind="flag",
    ),
    # Itemized deductions and credits
    InputDef("mortgage_interest", "taxpayer", "Deductions and credits", "Home mortgage interest"),
    InputDef(
        "real_estate_taxes", "taxpayer", "Deductions and credits", "Real estate taxes (personal)"
    ),
    InputDef(
        "personal_property_taxes", "taxpayer", "Deductions and credits", "Personal property taxes"
    ),
    InputDef(
        "charitable_cash", "taxpayer", "Deductions and credits", "Charitable contributions (cash)"
    ),
    InputDef("medical_expenses", "taxpayer", "Deductions and credits", "Medical expenses"),
    InputDef(
        "children_under_17",
        "taxpayer",
        "Deductions and credits",
        "Qualifying children under 17",
        kind="count",
    ),
    InputDef(
        "qbi_loss_carryforward",
        "taxpayer",
        "Deductions and credits",
        "Prior-year QBI loss carryforward",
        help="Enter as a positive amount.",
    ),
    InputDef(
        "prior_passive_loss",
        "taxpayer",
        "Deductions and credits",
        "Prior-year suspended passive losses",
        help="Enter as a positive amount.",
    ),
    # Payments and prior year
    InputDef(
        "prior_year_total_tax",
        "taxpayer",
        "Prior year and payments",
        "Prior-year total federal tax",
    ),
    InputDef("prior_year_agi", "taxpayer", "Prior year and payments", "Prior-year AGI"),
    InputDef(
        "federal_withholding", "taxpayer", "Prior year and payments", "Federal income tax withheld"
    ),
    InputDef(
        "federal_estimates_paid",
        "taxpayer",
        "Prior year and payments",
        "Federal estimates paid so far",
    ),
    InputDef(
        "state_withholding", "taxpayer", "Prior year and payments", "State income tax withheld"
    ),
    InputDef(
        "state_estimates_paid", "taxpayer", "Prior year and payments", "State estimates paid so far"
    ),
    InputDef(
        "local_tax_rate",
        "taxpayer",
        "Prior year and payments",
        "Maryland county tax rate",
        kind="percent",
        help="County or Baltimore City rate, for example 3.20.",
    ),
)

ENTITY_INPUTS: tuple[InputDef, ...] = (
    InputDef(
        "w2_wages_199a",
        "entity",
        "QBI",
        "W-2 wages for QBI (override)",
        help="Leave blank to use projected officer compensation and salaries.",
        forms=("1120-S", "1065", "Schedule C"),
    ),
    InputDef(
        "ubia",
        "entity",
        "QBI",
        "UBIA of qualified property",
        forms=("1120-S", "1065", "Schedule C"),
    ),
    InputDef(
        "qualified_property_additions",
        "entity",
        "Depreciation",
        "Qualified property placed in service this year",
        help="Cost of bonus-eligible property acquired after Jan. 19, 2025.",
    ),
    InputDef("sec179_elected", "entity", "Depreciation", "Section 179 expense elected"),
    InputDef(
        "book_depreciation_on_additions",
        "entity",
        "Depreciation",
        "Book depreciation already recorded on those additions",
    ),
    InputDef(
        "sec174a_transition",
        "entity",
        "Depreciation",
        "Remaining unamortized pre-2025 domestic R&E deducted this year",
    ),
    InputDef(
        "avg_gross_receipts",
        "entity",
        "Interest limit",
        "Average annual gross receipts, prior 3 years",
        help="Blank uses projected gross receipts as a proxy.",
    ),
    InputDef("business_interest_income", "entity", "Interest limit", "Business interest income"),
    InputDef(
        "interest_carryforward",
        "entity",
        "Interest limit",
        "Disallowed business interest carried forward",
    ),
    InputDef("qre_current", "entity", "Credits", "Qualified research expenses this year"),
    InputDef(
        "qre_prior3_avg", "entity", "Credits", "Average qualified research expenses, prior 3 years"
    ),
    InputDef(
        "nol_carryforward",
        "entity",
        "C corporation",
        "Net operating loss carryforward",
        forms=("1120",),
    ),
    InputDef(
        "dividends_paid",
        "entity",
        "C corporation",
        "Dividends paid to shareholders",
        forms=("1120",),
    ),
    InputDef(
        "dc_ubt_exempt",
        "entity",
        "State",
        "Exempt from DC unincorporated business tax",
        kind="flag",
        help="More than 80% of income from owners' personal services.",
        forms=("1065", "Schedule C"),
    ),
    InputDef(
        "qsbs_gross_assets",
        "entity",
        "C corporation",
        "Aggregate gross assets when stock was issued (QSBS test)",
        forms=("1120",),
    ),
)

OWNER_INPUTS: tuple[InputDef, ...] = (
    InputDef(
        "beginning_basis",
        "owner",
        "Basis",
        "Beginning stock or partnership basis",
        help="Blank means basis is not tested.",
    ),
    InputDef(
        "at_risk_amount",
        "owner",
        "Basis",
        "Amount at risk",
        help="Blank means the at-risk limit is not tested.",
    ),
    InputDef(
        "prior_suspended_loss",
        "owner",
        "Basis",
        "Prior-year losses suspended by basis",
        help="Enter as a positive amount.",
    ),
    InputDef(
        "beginning_debt_basis",
        "owner",
        "Basis",
        "Beginning debt basis (S corporation loans from the shareholder)",
    ),
    InputDef("capital_contributions", "owner", "Basis", "Capital contributions this year"),
    InputDef(
        "distributions",
        "owner",
        "Basis",
        "Distributions this year",
        help="Money distributed. Over basis is capital gain (Sec. 1368(b)(2); Sec. 731(a)).",
    ),
    InputDef(
        "shareholder_loans_made",
        "owner",
        "Basis",
        "New loans from the shareholder to the S corporation",
    ),
    InputDef(
        "shareholder_loan_repayments",
        "owner",
        "Basis",
        "Shareholder loans repaid by the S corporation",
    ),
    InputDef(
        "liabilities_share_change",
        "owner",
        "Basis",
        "Change in share of partnership liabilities",
        help="Increase positive, decrease negative (Sec. 752).",
    ),
    InputDef(
        "qsbs_years_held",
        "owner",
        "QSBS",
        "Years C corporation stock held",
        kind="count",
        help="Original-issue stock only.",
    ),
)

ALL_INPUTS: tuple[InputDef, ...] = TAXPAYER_INPUTS + ENTITY_INPUTS + OWNER_INPUTS
BY_KEY: dict[tuple[str, str], InputDef] = {(d.scope, d.key): d for d in ALL_INPUTS}
