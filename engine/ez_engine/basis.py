"""Owner basis roll-forward: S corporation stock and debt basis (Form 7203) and partnership
outside basis (Sec. 705, Sec. 752), plus C corporation stock basis.

Order for an S corporation (Reg. 1.1367-1(f)): increases for income items, then
distributions (Sec. 1368; the excess over stock basis is capital gain), then nondeductible
expenses, then losses and deductions, first against stock basis and then debt basis
(Sec. 1366(d)(1)). A partnership follows the same order (Rev. Rul. 66-94; Reg.
1.704-1(d)(2)) with the change in the partner's share of liabilities treated as a
contribution or distribution of money (Sec. 752(a), (b)); a distribution of money over basis
is gain (Sec. 731(a)(1)). Losses not allowed carry forward (Sec. 1366(d)(2); Sec. 704(d)).

Owner inputs used: beginning_basis, beginning_debt_basis (S corp), capital_contributions,
distributions, shareholder_loans_made, shareholder_loan_repayments (S corp),
liabilities_share_change (partnership), prior_suspended_loss.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.entity import EntityResult, Flow
from ez_engine.money import ZERO, cents

HUNDRED = Decimal(100)


@dataclass(frozen=True)
class BasisResult:
    taxpayer_id: str
    taxpayer_name: str
    entity_id: str
    entity_name: str
    return_form: str
    beginning_stock: Decimal
    beginning_debt: Decimal
    contributions: Decimal
    liabilities_change: Decimal
    income_increases: Decimal
    distributions: Decimal
    distribution_gain: Decimal  # distributions over stock basis: capital gain
    nondeductible: Decimal
    losses_current: Decimal  # this year's losses and deductions (positive)
    prior_suspended: Decimal
    loss_allowed_stock: Decimal
    loss_allowed_debt: Decimal
    loss_suspended: Decimal
    loans_made: Decimal
    loan_repayments: Decimal
    ending_stock: Decimal
    ending_debt: Decimal
    loss_limit: Decimal  # basis available for losses after increases and distributions
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in self.__dict__.items()
            if k != "flags"
        }
        out["flags"] = list(self.flags)
        return out


def _d(m: Mapping[str, Decimal], k: str) -> Decimal:
    return m.get(k, ZERO)


def compute_basis(
    flow: Flow,
    entity: EntityResult,
    taxpayer_name: str,
    owner_inputs: Mapping[str, Decimal],
) -> BasisResult | None:
    """Basis roll-forward for one person's interest in one entity. None when no beginning
    basis is entered (basis is then not tested)."""
    if "beginning_basis" not in owner_inputs:
        return None
    form = flow.source_form
    flags: list[str] = []
    s = flow.profit_pct / HUNDRED
    stock = _d(owner_inputs, "beginning_basis")
    debt = _d(owner_inputs, "beginning_debt_basis") if form == "1120-S" else ZERO
    contrib = _d(owner_inputs, "capital_contributions")
    dist = _d(owner_inputs, "distributions")
    loans = _d(owner_inputs, "shareholder_loans_made") if form == "1120-S" else ZERO
    repay = _d(owner_inputs, "shareholder_loan_repayments") if form == "1120-S" else ZERO
    liab = _d(owner_inputs, "liabilities_share_change") if form == "1065" else ZERO
    prior = _d(owner_inputs, "prior_suspended_loss")

    if form == "1120":
        end = cents(stock + contrib)
        if dist:
            flags.append(
                "C corporation distributions are dividends to the extent of earnings and "
                "profits (Sec. 301, 316); return of capital is not modeled, so stock basis is "
                "not reduced."
            )
        return BasisResult(
            flow.owner_id, taxpayer_name, flow.source_id, flow.source_name, form,
            stock, ZERO, contrib, ZERO, ZERO, dist, ZERO, ZERO, ZERO, ZERO, ZERO, ZERO, ZERO,
            ZERO, ZERO, end, ZERO, end, flags,
        )  # fmt: skip

    items = [
        flow.ordinary_income,
        flow.interest,
        flow.ordinary_dividends,
        flow.st_capital_gain,
        flow.lt_capital_gain,
        flow.rental_income,
    ]
    increases = cents(sum((x for x in items if x > 0), ZERO))
    losses = cents(sum((-x for x in items if x < 0), ZERO) + flow.charitable)
    nondeductible = cents(
        (entity.meals_nondeductible + entity.entertainment_nondeductible) * s
        + _d(owner_inputs, "other_nondeductible")  # the owner's share, e.g. penalties
    )

    # Liabilities: an increase is a deemed contribution, a decrease a deemed distribution.
    stock = stock + contrib + max(liab, ZERO) + increases
    money_out = dist + max(-liab, ZERO)
    dist_allowed = min(money_out, max(stock, ZERO))
    dist_gain = cents(money_out - dist_allowed)
    stock -= dist_allowed
    if dist_gain:
        flags.append(
            f"Distributions exceed basis by {dist_gain}; the excess is capital gain "
            + ("(Sec. 1368(b)(2))." if form == "1120-S" else "(Sec. 731(a)(1)).")
        )
    nd = min(nondeductible, max(stock, ZERO))
    stock -= nd
    debt = debt + loans
    loss_limit = cents(max(stock, ZERO) + max(debt, ZERO))
    total_loss = losses + prior
    from_stock = min(total_loss, max(stock, ZERO))
    stock -= from_stock
    from_debt = min(total_loss - from_stock, max(debt, ZERO))
    debt -= from_debt
    suspended = cents(total_loss - from_stock - from_debt)
    if repay:
        if repay > debt:
            flags.append(
                f"Loan repayments exceed debt basis by {cents(repay - debt)}; the excess is "
                "income (Reg. 1.1367-2(d)), not modeled."
            )
        debt = max(debt - repay, ZERO)
    if suspended:
        flags.append(f"Losses of {suspended} are suspended by basis and carry forward.")
    if form == "1120-S" and from_debt:
        flags.append(
            "Losses reduced debt basis; restoration from later income (Sec. 1367(b)(2)(B)) "
            "is not modeled."
        )
    if form == "1065":
        flags.append(
            "Partnership basis uses the liability change entered; Sec. 752 allocation of "
            "recourse and nonrecourse debt is not computed."
        )
    return BasisResult(
        taxpayer_id=flow.owner_id,
        taxpayer_name=taxpayer_name,
        entity_id=flow.source_id,
        entity_name=flow.source_name,
        return_form=form,
        beginning_stock=_d(owner_inputs, "beginning_basis"),
        beginning_debt=_d(owner_inputs, "beginning_debt_basis") if form == "1120-S" else ZERO,
        contributions=contrib,
        liabilities_change=liab,
        income_increases=increases,
        distributions=money_out,
        distribution_gain=dist_gain,
        nondeductible=cents(nd),
        losses_current=losses,
        prior_suspended=prior,
        loss_allowed_stock=cents(from_stock),
        loss_allowed_debt=cents(from_debt),
        loss_suspended=suspended,
        loans_made=loans,
        loan_repayments=repay,
        ending_stock=cents(stock),
        ending_debt=cents(debt),
        loss_limit=loss_limit,
        flags=flags,
    )
