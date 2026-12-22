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


def allowed(roles: frozenset[str], action: Action) -> bool:
    return bool(roles & MATRIX[action])


def permissions_for(roles: frozenset[str]) -> list[str]:
    return sorted(a.value for a in Action if allowed(roles, a))
