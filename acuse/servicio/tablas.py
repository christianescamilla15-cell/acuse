"""La bandeja de salida: lo aceptado y lo que falta por hacer, en la misma transacción.

``entregas`` dice en qué estado está cada una; ``salidas`` dice qué hacer con ella y cuándo. Van en la misma base a
propósito: si lo aceptado se guardara aquí y el aviso de mandarlo en una cola aparte, bastaría morirse entre las dos
escrituras para tener un trabajo aceptado que nadie va a mandar.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from acuse.persistencia import Base, FechaUTC


class SalidaORM(Base):
    """Una por entrega. ``abierta`` hasta que el RECEPTOR confirma: mandarla no la cierra."""

    __tablename__ = "salidas"
    __table_args__ = (
        # Parcial: indexa sólo lo pendiente. Buscar trabajo cuesta lo mismo con mil entregas históricas que con cien
        # millones.
        Index("ix_salidas_pendientes", "canal", "proximo_intento",
              postgresql_where=text("abierta"), sqlite_where=text("abierta")),
    )

    entrega_id: Mapped[str] = mapped_column(String(64), ForeignKey("entregas.id"), primary_key=True)
    canal: Mapped[str] = mapped_column(String(64), nullable=False)
    carga: Mapped[str] = mapped_column(Text, nullable=False)
    huella: Mapped[str] = mapped_column(String(64), nullable=False)
    centavos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    moneda: Mapped[str] = mapped_column(String(3), nullable=False)
    aceptada_en: Mapped[datetime] = mapped_column(FechaUTC, nullable=False)
    abierta: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Cuándo le vuelve a tocar: ya mismo, al vencer el plazo del acuse, tras una falla, o al terminar el arriendo de
    # quien la tiene. NULL en una abierta = apartada: no se reintenta sola, espera a una persona.
    proximo_intento: Mapped[datetime | None] = mapped_column(FechaUTC, nullable=True)
    # De quién es ahora. Quien quiera asentar un resultado tiene que traer ESTE valor.
    arriendo: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Quién la pidió. NULL en las que se aceptaron antes de que los clientes se identificaran.
    cliente: Mapped[str | None] = mapped_column(String(64), nullable=True)


__all__ = ["SalidaORM"]
