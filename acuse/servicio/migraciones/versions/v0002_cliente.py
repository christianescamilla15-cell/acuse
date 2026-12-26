"""Quién pidió cada pago.

Versión: 0002
Anterior: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("salidas", sa.Column("cliente", sa.String(64)))


def downgrade() -> None:
    op.drop_column("salidas", "cliente")
