"""Firm role permission matrix (SPEC.md, Users, roles and access)."""

from enum import StrEnum

ROLES = ("Admin", "Partner", "Manager", "Preparer", "Viewer")
ALL_TENANT_ROLES = frozenset({"Admin", "Partner"})


class Action(StrEnum):
    CREATE_WORKSPACE = "create_workspace"
    MANAGE_TEAM = "manage_team"
    EDIT_PLAN_DATA = "edit_plan_data"  # import data, edit projections and M-1s, run calc
    EDIT_RATE_TABLES = "edit_rate_tables"
    VIEW = "view"
    MANAGE_CONNECTIONS = "manage_connections"
    CLOSE_BOOKS = "close_books"  # lock and reopen a month-end close


MATRIX: dict[Action, frozenset[str]] = {
    Action.CREATE_WORKSPACE: frozenset({"Admin", "Partner", "Manager"}),
    Action.MANAGE_TEAM: frozenset({"Admin", "Partner", "Manager"}),
    Action.EDIT_PLAN_DATA: frozenset({"Partner", "Manager", "Preparer"}),
    Action.EDIT_RATE_TABLES: frozenset({"Admin", "Partner"}),
    Action.VIEW: frozenset(ROLES),
    Action.MANAGE_CONNECTIONS: frozenset({"Admin"}),
    Action.CLOSE_BOOKS: frozenset({"Partner", "Manager"}),
}

# Within a tenant, a Preparer may edit only with the preparer plan role (assigned plans).
PREPARER_EDIT_PLAN_ROLES = frozenset({"preparer", "manager", "partner"})

# Each family, company and deal has its own team, and each member has a role on that record.
# The record role and the firm role must both allow an action (the firm role is a ceiling).
RECORD_ROLES = ("partner", "manager", "preparer", "viewer")
RECORD_ROLE_RANK = {r: i for i, r in enumerate(reversed(RECORD_ROLES))}
RECORD_TO_FIRM = {
    "partner": "Partner",
    "manager": "Manager",
    "preparer": "Preparer",
    "viewer": "Viewer",
}
# A client member sees the record through the client portal only; it opens no staff route.
CLIENT_ROLE = "client"
# Firm-level actions are decided by the firm role alone.
FIRM_ONLY_ACTIONS = frozenset({Action.EDIT_RATE_TABLES, Action.MANAGE_CONNECTIONS})


def best_role(roles: list[str]) -> str | None:
    known = [r for r in roles if r in RECORD_ROLE_RANK]
    return max(known, key=lambda r: RECORD_ROLE_RANK[r]) if known else None


def record_allows(record_role: str, action: Action) -> bool:
    return RECORD_TO_FIRM.get(record_role, "") in MATRIX[action]


def allowed(roles: frozenset[str], action: Action) -> bool:
    return bool(roles & MATRIX[action])


def permissions_for(roles: frozenset[str]) -> list[str]:
    return sorted(a.value for a in Action if allowed(roles, a))
