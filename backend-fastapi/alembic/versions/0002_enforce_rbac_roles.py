"""enforce two RBAC roles and one administrator

Revision ID: 0002_enforce_rbac_roles
Revises: 0001_init_baseline
Create Date: 2026-11-01 14:50:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_enforce_rbac_roles"
down_revision: Union[str, None] = "0001_init_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Migrate legacy roles (for example, "foreigner") to the standard user role
    # before enforcing the two-role constraint.
    op.execute("UPDATE users SET role = 'user' WHERE role NOT IN ('admin', 'user')")
    op.create_check_constraint(
        "ck_users_valid_role",
        "users",
        "role IN ('admin', 'user')",
    )
    op.create_index(
        "uq_users_single_admin",
        "users",
        ["role"],
        unique=True,
        postgresql_where=sa.text("role = 'admin'"),
    )


def downgrade() -> None:
    op.drop_index("uq_users_single_admin", table_name="users")
    op.drop_constraint("ck_users_valid_role", "users", type_="check")
