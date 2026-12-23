"""Esquema inicial del servicio: entregas, corridas, bitácora y bandeja de salida.

Versión: 0001
Anterior: ninguna
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

FECHA = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "entregas",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("trabajo_id", sa.String(64), nullable=False),
        sa.Column("referencia", sa.String(160), nullable=False),
        sa.Column("canal", sa.String(64)),
        sa.Column("estado", sa.String(16), nullable=False),
        sa.Column("intentos", sa.Integer, nullable=False),
        sa.Column("plazo_acuse_s", sa.Integer, nullable=False),
        sa.Column("enviado_en", FECHA),
        sa.Column("acusado_en", FECHA),
        sa.Column("acuse_por", sa.String(120)),
        sa.Column("detalle", sa.Text, nullable=False),
        sa.Column("idempotencia", sa.String(255), nullable=False),
        sa.Column("lote", sa.String(80)),
        sa.Column("creado_en", FECHA, nullable=False),
    )
    op.create_index("ix_entregas_referencia", "entregas", ["referencia"])
    op.create_index("ix_entregas_canal", "entregas", ["canal"])
    op.create_index("ix_entregas_estado", "entregas", ["estado"])
    op.create_index("ix_entregas_lote", "entregas", ["lote"])
    op.create_index("ix_entregas_idempotencia", "entregas", ["idempotencia"], unique=True)

    op.create_table(
        "corridas",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("iniciada_en", FECHA, nullable=False),
        sa.Column("terminada_en", FECHA),
        *(sa.Column(n, sa.Integer, nullable=False)
          for n in ("tomados", "enrutados", "enviados", "acusados", "rechazados", "fallidos")),
        sa.Column("estado", sa.String(16), nullable=False),
        sa.Column("detalle", sa.Text, nullable=False),
    )
    op.create_index("ix_corridas_estado", "corridas", ["estado"])

    op.create_table(
        "eventos",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("entrega_id", sa.String(64), sa.ForeignKey("entregas.id")),
        sa.Column("momento", FECHA, nullable=False),
        sa.Column("tipo", sa.String(40), nullable=False),
        sa.Column("actor", sa.String(120)),
        sa.Column("detalle", sa.Text, nullable=False),
    )
    op.create_index("ix_eventos_entrega_id", "eventos", ["entrega_id"])
    op.create_index("ix_eventos_tipo", "eventos", ["tipo"])

    op.create_table(
        "salidas",
        sa.Column("entrega_id", sa.String(64), sa.ForeignKey("entregas.id"), primary_key=True),
        sa.Column("canal", sa.String(64), nullable=False),
        sa.Column("carga", sa.Text, nullable=False),
        sa.Column("huella", sa.String(64), nullable=False),
        sa.Column("centavos", sa.BigInteger, nullable=False),
        sa.Column("moneda", sa.String(3), nullable=False),
        sa.Column("aceptada_en", FECHA, nullable=False),
        sa.Column("abierta", sa.Boolean, nullable=False),
        sa.Column("proximo_intento", FECHA),
        sa.Column("arriendo", sa.String(120)),
    )
    op.create_index(
        "ix_salidas_pendientes", "salidas", ["canal", "proximo_intento"],
        postgresql_where=sa.text("abierta"), sqlite_where=sa.text("abierta"),
    )


def downgrade() -> None:
    for tabla in ("salidas", "eventos", "corridas", "entregas"):
        op.drop_table(tabla)
