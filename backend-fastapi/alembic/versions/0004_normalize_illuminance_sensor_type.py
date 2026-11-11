"""normalize illuminance sensor type

Revision ID: 0004_normalize_illuminance_sensor_type
Revises: 0003_add_refresh_token_sessions
Create Date: 2026-11-11 16:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_normalize_illuminance_sensor_type"
down_revision: Union[str, None] = "0003_add_refresh_token_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Keep ``illuminance`` when legacy and canonical readings overlap."""
    connection = op.get_bind()
    if not sa.inspect(connection).has_table("sensor_readings"):
        return

    # The unique key includes (time, device_id, sensor_type). Delete a legacy
    # duplicate before renaming it, otherwise the UPDATE could violate it.
    connection.execute(
        sa.text(
            """
            DELETE FROM sensor_readings AS legacy
            USING sensor_readings AS canonical
            WHERE legacy.sensor_type = 'light'
              AND canonical.sensor_type = 'illuminance'
              AND canonical.time = legacy.time
              AND canonical.device_id = legacy.device_id
            """
        )
    )
    connection.execute(
        sa.text(
            """
            UPDATE sensor_readings
            SET sensor_type = 'illuminance'
            WHERE sensor_type = 'light'
            """
        )
    )


def downgrade() -> None:
    # Canonicalization is intentionally irreversible: the original source key
    # cannot be recovered once legacy rows have been merged.
    pass
