"""The pre-deploy guard refuses a database role that bypasses row-level security."""

import pytest

from tests.api.conftest import ADMIN_URL


def test_app_role_passes(database: str) -> None:
    from app.rls_guard import check_role

    check_role(database)


def test_superuser_role_fails(database: str) -> None:
    from app.rls_guard import RlsBypassError, check_role

    with pytest.raises(RlsBypassError):
        check_role(ADMIN_URL)
