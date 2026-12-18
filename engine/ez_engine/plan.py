"""Whole-plan orchestration for multi-entity structures.

Entities can be owned by people or by other entities. Disregarded entities fold into their
owner: into the parent entity's books when the owner is an entity, or onto Schedule C when
the owner is a person (Reg. 301.7701-2(a)). Entities are computed bottom up, so each K-1
reaches its owner before the owner's return is computed; a cycle in the ownership graph is an
error. Then each person's 1040 and resident state return are computed from the K-1s that
reach them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from ez_engine.book_to_tax import PLLine
from ez_engine.entity import EntityInput, EntityResult, Flow, OwnerEdge, compute_entity
from ez_engine.individual import Form1040Input, Form1040Result, compute_1040
from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable

HUNDRED = Decimal("100")
MARGINAL_STEP = Decimal("1000")


class StructureError(ValueError):
    """The ownership graph cannot be computed (cycle or broken disregarded chain)."""


@dataclass(frozen=True)
class PlanEntity:
    id: str
    name: str
    return_form: str  # 1120-S, 1065, 1120, Schedule C, Disregarded
    lines: tuple[PLLine, ...] = ()
    state: str = ""
    sstb: bool = False
    ptet_elected: bool = False
    inputs: Mapping[str, Decimal] = field(default_factory=dict)
    has_books: bool = True


@dataclass(frozen=True)
class PlanOwnership:
    owner_id: str
    owner_kind: str  # taxpayer, entity, or outside (not modeled; its share stops there)
    owned_id: str
    profit_pct: Decimal
    material_participation: bool = True
    limited_partner: bool = False
    owner_type: str = ""  # outside owners only
    owner_name: str = ""  # outside owners only


@dataclass(frozen=True)
class PlanTaxpayer:
    id: str
    name: str
    filing_status: str
    w2_wages: Decimal = ZERO
    state: str = ""
    inputs: Mapping[str, Decimal] = field(default_factory=dict)
    owner_inputs: Mapping[str, Mapping[str, Decimal]] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanInput:
    tax_year: int
    entities: tuple[PlanEntity, ...]
    taxpayers: tuple[PlanTaxpayer, ...]
    ownership: tuple[PlanOwnership, ...]


@dataclass(frozen=True)
class PlanResult:
    entities: list[EntityResult]
    taxpayers: list[Form1040Result]
    marginal: dict[str, Decimal]
    order: list[str]
    folded: dict[str, str]  # disregarded entity id -> where it was reported
    warnings: list[str]

    @property
    def individual_federal(self) -> Decimal:
        return cents(sum((r.total_federal_tax for r in self.taxpayers), ZERO))

    @property
    def individual_state(self) -> Decimal:
        return cents(sum((r.lines["state_tax"] for r in self.taxpayers), ZERO))

    @property
    def corporate_federal(self) -> Decimal:
        return cents(sum((e.federal_tax for e in self.entities), ZERO))

    @property
    def entity_state(self) -> Decimal:
        return cents(sum((e.state_tax for e in self.entities), ZERO))

    @property
    def total(self) -> Decimal:
        return cents(
            self.individual_federal
            + self.individual_state
            + self.corporate_federal
            + self.entity_state
        )


def _resolve_disregarded(
    pi: PlanInput,
) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """Map each disregarded entity to its tax owner: ('entity', id) or ('taxpayer', id)."""
    by_id = {e.id: e for e in pi.entities}
    owners: dict[str, list[PlanOwnership]] = {}
    for o in pi.ownership:
        owners.setdefault(o.owned_id, []).append(o)
    target: dict[str, tuple[str, str]] = {}
    warnings: list[str] = []
    for e in pi.entities:
        if e.return_form != "Disregarded":
            continue
        seen = {e.id}
        cur = e
        while True:
            ow = owners.get(cur.id, [])
            if len(ow) != 1 or ow[0].profit_pct != HUNDRED:
                raise StructureError(
                    f"{cur.name} is disregarded and needs exactly one owner at 100%."
                )
            o = ow[0]
            if o.owner_kind == "outside":
                raise StructureError(
                    f"{cur.name} is disregarded into an outside owner, so it is not part of this "
                    "plan. Remove it, or give it a return form."
                )
            if o.owner_kind == "taxpayer":
                target[e.id] = ("taxpayer", o.owner_id)
                break
            parent = by_id.get(o.owner_id)
            if parent is None:
                raise StructureError(f"{cur.name} has an owner that is not in this client.")
            if parent.id in seen:
                raise StructureError(f"Ownership cycle through {parent.name}.")
            seen.add(parent.id)
            if parent.return_form != "Disregarded":
                target[e.id] = ("entity", parent.id)
                break
            cur = parent
    return target, warnings


def _topological(ids: list[str], edges: dict[str, set[str]], names: dict[str, str]) -> list[str]:
    """Order entities so every owned entity comes before its entity owners."""
    deps: dict[str, set[str]] = {i: set() for i in ids}
    for owned, owners in edges.items():
        for owner in owners:
            if owner in deps and owned in deps:
                deps[owner].add(owned)
    indeg = {i: len(deps[i]) for i in ids}
    ready = sorted([i for i in ids if indeg[i] == 0], key=lambda i: names[i])
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for owner in sorted(edges.get(n, set()), key=lambda i: names.get(i, i)):
            if owner in indeg:
                indeg[owner] -= 1
                if indeg[owner] == 0:
                    ready.append(owner)
    if len(order) != len(ids):
        stuck = ", ".join(sorted(names[i] for i in ids if i not in order))
        raise StructureError(f"Ownership cycle: {stuck}. An entity cannot own itself.")
    return order


def build_entity_inputs(
    pi: PlanInput,
) -> tuple[dict[str, EntityInput], list[str], dict[str, str], list[str]]:
    """Fold disregarded entities and return entity inputs, computation order, the fold map and
    structure warnings."""
    target, warnings = _resolve_disregarded(pi)
    names = {e.id: e.name for e in pi.entities} | {t.id: t.name for t in pi.taxpayers}
    folded: dict[str, str] = {}

    # Effective entities: non-disregarded ones, plus a Schedule C for each disregarded entity
    # owned (through a chain) by a person.
    eff: dict[str, PlanEntity] = {}
    for e in pi.entities:
        if e.return_form != "Disregarded":
            eff[e.id] = e
    for e in pi.entities:
        if e.return_form == "Disregarded":
            if target[e.id][0] == "taxpayer":
                eff[e.id] = replace(e, return_form="Schedule C")
                folded[e.id] = "Schedule C"
    for e in pi.entities:
        if e.return_form == "Disregarded" and target[e.id][0] == "entity":
            parent_id = target[e.id][1]
            p = eff[parent_id]
            merged_inputs = dict(p.inputs)
            for k, v in e.inputs.items():
                merged_inputs[k] = merged_inputs.get(k, ZERO) + v
            eff[parent_id] = replace(
                p,
                lines=p.lines + e.lines,
                inputs=merged_inputs,
                has_books=p.has_books or e.has_books,
            )
            folded[e.id] = f"included in {p.name}"

    def owner_of(o: PlanOwnership) -> tuple[str, str]:
        if o.owner_kind == "entity" and o.owner_id in target:
            k, i = target[o.owner_id]
            if k == "taxpayer":
                return "taxpayer", i
            return "entity", i
        return o.owner_kind, o.owner_id

    edges: dict[str, set[str]] = {}
    owner_edges: dict[str, list[OwnerEdge]] = {i: [] for i in eff}
    for o in pi.ownership:
        owned = o.owned_id
        if owned in target and target[owned][0] == "entity":
            continue  # folded into its parent; the parent's own owners apply
        if owned in target:  # disregarded owned by a person: Schedule C
            k, i = target[owned]
            owner_edges[owned] = [OwnerEdge(i, names.get(i, ""), "taxpayer", HUNDRED)]
            continue
        if owned not in eff:
            continue
        kind, oid = owner_of(o)
        if kind == "entity" and oid == owned:
            raise StructureError(f"{names[owned]} cannot own itself.")
        owner_edges[owned].append(
            OwnerEdge(
                oid,
                names.get(oid, o.owner_name),
                kind,
                o.profit_pct,
                o.material_participation,
                o.limited_partner,
                o.owner_type,
            )
        )
        if kind == "entity":
            edges.setdefault(owned, set()).add(oid)
    order = _topological(list(eff), edges, names)
    inputs = {
        i: EntityInput(
            entity_id=i,
            entity_name=e.name,
            return_form=e.return_form,
            tax_year=pi.tax_year,
            lines=e.lines,
            owners=tuple(owner_edges[i]),
            state=e.state,
            sstb=e.sstb,
            ptet_elected=e.ptet_elected,
            inputs=e.inputs,
        )
        for i, e in eff.items()
    }
    for i, e in eff.items():
        if not owner_edges[i]:
            warnings.append(f"{e.name} has no owner.")
        if not e.has_books:
            warnings.append(f"{e.name}: no committed books batch; projection is empty.")
    return inputs, order, folded, warnings


def compute_plan(pi: PlanInput, rates: RateTable, marginal: bool = True) -> PlanResult:
    inputs, order, folded, warnings = build_entity_inputs(pi)
    inbound: dict[str, list[Flow]] = {}
    to_people: dict[str, list[Flow]] = {}
    results: list[EntityResult] = []
    for eid in order:
        ei = replace(inputs[eid], inbound=tuple(inbound.get(eid, [])))
        r = compute_entity(ei, rates)
        results.append(r)
        for f in r.flows:
            if f.owner_kind == "entity":
                inbound.setdefault(f.owner_id, []).append(f)
            elif f.owner_kind == "outside":
                continue  # an outside owner's share is reported on the K-1 and stops there
            else:
                to_people.setdefault(f.owner_id, []).append(f)
    people: list[Form1040Result] = []
    marg: dict[str, Decimal] = {}
    for tp in pi.taxpayers:
        fi = Form1040Input(
            taxpayer_id=tp.id,
            taxpayer_name=tp.name,
            tax_year=pi.tax_year,
            filing_status=tp.filing_status,
            w2_wages=tp.w2_wages,
            flows=tuple(to_people.get(tp.id, [])),
            state=tp.state,
            inputs=tp.inputs,
            owner_inputs=tp.owner_inputs,
        )
        res = compute_1040(fi, rates)
        people.append(res)
        if marginal:
            bumped = dict(tp.inputs)
            bumped["other_income"] = bumped.get("other_income", ZERO) + MARGINAL_STEP
            r2 = compute_1040(replace(fi, inputs=bumped), rates)
            marg[tp.id] = ((r2.total_tax - res.total_tax) / MARGINAL_STEP).quantize(
                Decimal("0.0001")
            )
    return PlanResult(results, people, marg, order, folded, warnings)


def plan_result_dict(pr: PlanResult, rates_verified: bool) -> dict[str, object]:
    return {
        "entities": [e.as_dict() for e in pr.entities],
        "taxpayers": [
            p.as_dict() | {"marginal_rate": str(pr.marginal.get(p.taxpayer_id, ""))}
            for p in pr.taxpayers
        ],
        "individual_federal_tax": str(pr.individual_federal),
        "individual_state_tax": str(pr.individual_state),
        "corporate_federal_tax": str(pr.corporate_federal),
        "entity_state_tax": str(pr.entity_state),
        "projected_federal_tax": str(cents(pr.individual_federal + pr.corporate_federal)),
        "projected_total_tax": str(pr.total),
        "structure": {"order": pr.order, "folded": pr.folded, "warnings": pr.warnings},
        "rates_verified": rates_verified,
    }
