from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.api.v1 import auth
from app.models import User
from app.schemas.token import RefreshTokenRequest, Token


class ScalarResult:
    def __init__(self, value: str | None) -> None:
        self.value = value

    def scalar_one_or_none(self) -> str | None:
        return self.value


class FakeSession:
    def __init__(self, consumed_id: str | None) -> None:
        self.user = User(
            id=7,
            email="owner@example.com",
            password_hash="unused",
            role="user",
            is_active=True,
            token_version=3,
            created_at=datetime.now(UTC),
        )
        self.consumed_id = consumed_id
        self.committed = False
        self.rolled_back = False

    def get(self, model, key):
        return self.user if model is User and key == self.user.id else None

    def execute(self, _statement) -> ScalarResult:
        return ScalarResult(self.consumed_id)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


def configure_refresh_mocks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        auth,
        "decode_token",
        lambda *_args, **_kwargs: {
            "sub": "7",
            "jti": "a" * 32,
            "tv": 3,
        },
    )
    monkeypatch.setattr(
        auth,
        "issue_token_pair",
        lambda _user, _db: Token(access_token="access", refresh_token="refresh"),
    )


def test_refresh_rotation_returns_tokens_for_atomic_winner(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_refresh_mocks(monkeypatch)
    db = FakeSession(consumed_id="a" * 32)
    result = auth.refresh_tokens(RefreshTokenRequest(refresh_token="signed"), db=db)
    assert result.access_token == "access"
    assert db.committed is True


def test_refresh_rotation_rejects_atomic_loser(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_refresh_mocks(monkeypatch)
    db = FakeSession(consumed_id=None)
    with pytest.raises(HTTPException) as error:
        auth.refresh_tokens(RefreshTokenRequest(refresh_token="signed"), db=db)
    assert error.value.status_code == 401
    assert db.rolled_back is True
