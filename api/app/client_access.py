"""Grant client portal access from configuration: ``python -m app.client_access``.

Runs on deploy after the seed. CLIENT_ACCESS_GRANTS is a JSON list; each grant names one
email and the records it may see in the portal:

    [{"email": "client@example.com", "oid": "<optional Entra object id>",
      "families": ["Sample*"], "owned_companies": true, "deals": ["*Test*"],
      "linked_deals": true}]

Names match case-insensitively with * wildcards. "owned_companies" adds the companies each
matched family owns; "linked_deals" adds deals whose parties or target are among the matched
records. Idempotent: an existing membership is left as it is (a staff role is never
changed to client). Logs counts and record ids only, never names or emails.
"""

from __future__ import annotations

import fnmatch
import json
import os
import uuid
from typing import Any

from sqlalchemy import func, select

from app.db import DbScope, scoped_session
from app.models import Tenant, TenantLink, TenantMember
from app.permissions import CLIENT_ROLE


def _match(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name.casefold(), p.casefold()) for p in patterns)


def targets(grant: dict[str, Any]) -> list[uuid.UUID]:
    return [t for t, _ in targets_with_kind(grant)]


def targets_with_kind(grant: dict[str, Any]) -> list[tuple[uuid.UUID, str]]:
    families = [str(x) for x in grant.get("families", [])]
    companies = [str(x) for x in grant.get("companies", [])]
    deals = [str(x) for x in grant.get("deals", [])]
    with scoped_session(DbScope(all_tenants=True)) as db:
        rows = db.scalars(select(Tenant).where(Tenant.status != "deleted")).all()
        links = db.scalars(select(TenantLink)).all()
    kinds = {t.id: t.kind for t in rows}
    out: list[uuid.UUID] = []
    fam = [t.id for t in rows if t.kind == "family" and _match(t.name, families)]
    out += fam
    out += [t.id for t in rows if t.kind == "company" and _match(t.name, companies)]
    out += [t.id for t in rows if t.kind == "deal" and _match(t.name, deals)]
    if grant.get("owned_companies"):
        out += [
            lk.to_tenant_id for lk in links if lk.relation == "owner" and lk.from_tenant_id in fam
        ]
    if grant.get("linked_deals"):
        mine = set(out)
        out += [
            lk.from_tenant_id
            for lk in links
            if lk.relation in ("party", "target")
            and lk.to_tenant_id in mine
            and kinds.get(lk.from_tenant_id) == "deal"
        ]
    return [(t, kinds.get(t, "")) for t in dict.fromkeys(out) if t in kinds]


def apply(grants: list[dict[str, Any]]) -> list[tuple[str, int, int]]:
    """Returns ("kind id", added, kept) per record touched."""
    report = []
    for g in grants:
        email = str(g["email"]).strip().lower()
        oid = str(g.get("oid") or "") or None
        for tid, kind in targets_with_kind(g):
            with scoped_session(DbScope(tenant_id=str(tid))) as db:
                m = db.scalars(
                    select(TenantMember).where(
                        TenantMember.tenant_id == tid, func.lower(TenantMember.email) == email
                    )
                ).first()
                if m is None:
                    db.add(
                        TenantMember(
                            tenant_id=tid,
                            email=email,
                            user_oid=oid,
                            display_name=str(g.get("display_name", "")),
                            plan_role=CLIENT_ROLE,
                        )
                    )
                    report.append((f"{kind} {tid}", 1, 0))
                else:
                    if m.plan_role == CLIENT_ROLE and oid and m.user_oid is None:
                        m.user_oid = oid
                    report.append((f"{kind} {tid}", 0, 1))
    return report


def main() -> None:
    raw = os.environ.get("CLIENT_ACCESS_GRANTS", "").strip()
    if not raw:
        print("client access: no grants configured")
        return
    grants = json.loads(raw)
    report = apply(grants)
    added = sum(a for _, a, _ in report)
    print(f"client access: {added} added, {len(report) - added} already present")
    for tid, a, _ in report:
        print(f"  record {tid}: {'added' if a else 'present'}")


if __name__ == "__main__":
    main()
