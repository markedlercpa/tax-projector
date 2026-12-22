"""Database engine and tenant-scoped sessions.

Every transaction in a scoped session starts with ``set_config(..., true)`` (the
parameterized form of ``SET LOCAL``), so row-level security sees the tenant even after a
commit opens a new transaction.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        _engine = create_engine(get_settings().sqlalchemy_url, pool_pre_ping=True)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None


@dataclass(frozen=True)
class DbScope:
    tenant_id: str = ""
    user_oid: str = ""
    user_email: str = ""
    all_tenants: bool = False
    # Records this session may read and write. Empty means just tenant_id.
    read_tenants: tuple[str, ...] = ()
    write_tenants: tuple[str, ...] = ()


def _apply_scope(session: Session, _tx: Any, conn: Connection) -> None:
    scope: DbScope = session.info.get("scope", DbScope())
    conn.execute(
        text(
            "SELECT set_config('app.tenant_id', :t, true), set_config('app.user_oid', :o, true),"
            " set_config('app.user_email', :e, true), set_config('app.all_tenants', :a, true),"
            " set_config('app.read_tenants', :r, true), set_config('app.write_tenants', :w, true)"
        ),
        {
            "t": scope.tenant_id,
            "o": scope.user_oid,
            "e": scope.user_email.lower(),
            "a": "on" if scope.all_tenants else "off",
            "r": ",".join(scope.read_tenants),
            "w": ",".join(scope.write_tenants),
        },
    )


def new_session(scope: DbScope) -> Session:
    get_engine()
    assert _factory is not None
    s = _factory()
    s.info["scope"] = scope
    event.listen(s, "after_begin", _apply_scope)
    return s


def set_scope(session: Session, scope: DbScope) -> None:
    """Change scope; takes effect on the next transaction (commit first)."""
    session.info["scope"] = scope


@contextmanager
def scoped_session(scope: DbScope) -> Iterator[Session]:
    s = new_session(scope)
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
