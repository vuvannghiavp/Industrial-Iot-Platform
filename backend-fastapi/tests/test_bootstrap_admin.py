from types import SimpleNamespace

import pytest

from app import main
from app.models import RefreshTokenSession, User


class FakeUserQuery:
    def __init__(
        self,
        target_user: User | None,
        existing_admin: User | None,
    ) -> None:
        self.target_user = target_user
        self.existing_admin = existing_admin

    def filter(self, *_criteria: object) -> "FakeUserQuery":
        return self

    def first(self) -> User | None:
        return self.target_user

    def one_or_none(self) -> User | None:
        return self.existing_admin


class FakeRefreshTokenQuery:
    def __init__(self) -> None:
        self.updated_values: dict | None = None

    def filter(self, *_criteria: object) -> "FakeRefreshTokenQuery":
        return self

    def update(self, values: dict, synchronize_session: bool) -> int:
        assert synchronize_session is False
        self.updated_values = values
        return 1


class FakeSession:
    def __init__(
        self,
        target_user: User | None = None,
        existing_admin: User | None = None,
    ) -> None:
        self.user_query = FakeUserQuery(target_user, existing_admin)
        self.refresh_query = FakeRefreshTokenQuery()
        self.added_users: list[User] = []
        self.committed = False
        self.flushed = False

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        return None

    def query(self, model: type) -> FakeUserQuery | FakeRefreshTokenQuery:
        if model is User:
            return self.user_query
        assert model is RefreshTokenSession
        return self.refresh_query

    def add(self, user: User) -> None:
        self.added_users.append(user)

    def flush(self) -> None:
        self.flushed = True

    def commit(self) -> None:
        self.committed = True


def _configure_bootstrap(monkeypatch: pytest.MonkeyPatch, replace: bool) -> None:
    monkeypatch.setattr(
        main,
        "get_settings",
        lambda: SimpleNamespace(
            bootstrap_admin_email="new-admin@example.com",
            bootstrap_admin_password="StrongPassword123",
            bootstrap_admin_replace_existing=replace,
        ),
    )
    monkeypatch.setattr(main, "hash_password", lambda password: f"hashed:{password}")


def test_bootstrap_admin_creates_admin_when_none_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession()
    _configure_bootstrap(monkeypatch, replace=False)
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    main.bootstrap_admin()

    assert len(session.added_users) == 1
    assert session.added_users[0].email == "new-admin@example.com"
    assert session.added_users[0].role == "admin"
    assert session.committed


def test_bootstrap_replacement_disables_old_admin_and_revokes_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_admin = User(
        id=1,
        email="old-admin@example.com",
        password_hash="existing-hash",
        role="admin",
        is_active=True,
        token_version=4,
    )
    session = FakeSession(existing_admin=old_admin)
    _configure_bootstrap(monkeypatch, replace=True)
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    main.bootstrap_admin()

    assert old_admin.role == "user"
    assert old_admin.is_active is False
    assert old_admin.token_version == 5
    assert session.flushed
    assert session.refresh_query.updated_values is not None
    assert session.added_users[0].email == "new-admin@example.com"
    assert session.committed


def test_bootstrap_does_not_replace_admin_without_explicit_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_admin = User(
        id=1,
        email="old-admin@example.com",
        password_hash="existing-hash",
        role="admin",
        is_active=True,
        token_version=0,
    )
    session = FakeSession(existing_admin=old_admin)
    _configure_bootstrap(monkeypatch, replace=False)
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    main.bootstrap_admin()

    assert old_admin.role == "admin"
    assert old_admin.is_active is True
    assert session.added_users == []
    assert not session.committed
