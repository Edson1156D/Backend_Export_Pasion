from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261127_0003"
down_revision: Union[str, None] = "20261127_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "predicciones_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("unit_type", sa.String(length=10), nullable=False),
        sa.Column("semana_objetivo", sa.Date(), nullable=False),
        sa.Column("unidades_predichas", sa.Numeric(12, 2), nullable=False),
        sa.Column("probabilidad", sa.Numeric(8, 4), nullable=False),
        sa.Column("version", sa.String(length=100), nullable=False),
        sa.Column("origen", sa.String(length=20), nullable=False),
        sa.Column("entrada", postgresql.JSONB(), nullable=False),
        sa.Column("salida", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_predicciones_log_created_at",
        "predicciones_log",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_predicciones_log_created_at", table_name="predicciones_log")
    op.drop_table("predicciones_log")
