import pytest
from fastapi import HTTPException

from app.api.deps import require_role
from app.models.user import User


def test_analyst_role_is_allowed_for_analyst_routes():
    analyst = User(role="analyst")

    assert require_role("admin", "analyst")(analyst) is analyst


def test_unknown_role_is_denied():
    user = User(role="guest")

    with pytest.raises(HTTPException) as error:
        require_role("admin", "analyst")(user)

    assert error.value.status_code == 403
