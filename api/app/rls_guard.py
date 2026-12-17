"""Fail closed when the database role can bypass row-level security.

Superusers and roles with BYPASSRLS ignore every policy, even with FORCE ROW LEVEL SECURITY,
so tenant isolation would silently stop working. The pre-deploy step runs this check
(through app.seed) and the deploy fails instead of shipping an unisolated API.
"""

import psycopg


class RlsBypassError(RuntimeError):
    pass


def check_role(url: str) -> None:
    with psycopg.connect(url) as c:
        row = c.execute(
            "select current_user, rolsuper, rolbypassrls from pg_roles where rolname = current_user"
        ).fetchone()
    if row is None:
        raise RlsBypassError("Could not read the database role.")
    user, superuser, bypass = row
    if superuser or bypass:
        raise RlsBypassError(
            f"Database role {user} bypasses row-level security (superuser or BYPASSRLS). "
            "Connect as a role without those attributes."
        )
