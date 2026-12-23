"""La conexión a la base: con un tope en cada espera, y sabiendo distinguir «no hay base» de «esto no se pudo»."""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import InterfaceError, InternalError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolAgotado

# Lo que contesta un servidor que se apaga, que todavía no abre o que dejó de ser la primaria.
NO_ATIENDE = {"57P01", "57P02", "57P03", "25006"}
TABLA_OCUPADA = "55P03"


def conectar(url: str, *, consulta_ms: int = 5000) -> Engine:
    """Con límites en todo: una base que cambia de primaria no avisa, simplemente deja de contestar.

    ``consulta_ms=0`` quita sólo el de cada consulta. Es para migrar: un índice sobre una tabla grande tarda minutos.
    """
    if not url.startswith("postgresql"):
        return create_engine(url)
    return create_engine(
        # Con la base sana, una conexión se desocupa en milisegundos: esperar más de un segundo ya es otra cosa.
        url, pool_size=8, max_overflow=4, pool_timeout=1, pool_pre_ping=True, pool_recycle=300,
        connect_args={
            "connect_timeout": 2,
            # Milisegundos sin que el otro lado confirme lo enviado antes de dar por muerta la conexión…
            "tcp_user_timeout": 3000,
            # …y si ya no falta que confirme nada, porque el COMMIT le llegó y lo que falta es su respuesta, se le
            # pregunta si sigue ahí. Sin esto, el sistema operativo tarda dos horas en hacerlo.
            "keepalives": 1, "keepalives_idle": 5, "keepalives_interval": 2, "keepalives_count": 3,
            "options":
                f"-c statement_timeout={consulta_ms} -c lock_timeout=3000 -c idle_in_transaction_session_timeout=10000",
            # Si la dirección todavía lleva a la primaria anterior, ya degradada, no se queda pegado a ella.
            "target_session_attrs": "read-write",
        },
    )


def falta_la_base(exc: Exception) -> bool:
    """Falso si la base contestó y lo que falló fue esta operación: un candado ocupado o una consulta lenta."""
    if not isinstance(exc, (OperationalError, InterfaceError, InternalError)):
        return isinstance(exc, PoolAgotado)
    estado = codigo(exc)
    return estado is None or estado[:2] == "08" or estado in NO_ATIENDE


def codigo(exc: Exception) -> str | None:
    """El código con el que PostgreSQL explica un error, si alcanzó a contestar."""
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


__all__ = ["TABLA_OCUPADA", "codigo", "conectar", "falta_la_base"]
