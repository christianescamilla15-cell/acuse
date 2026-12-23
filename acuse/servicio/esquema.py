"""El esquema de la base: a qué versión debe estar, si ya está, y cómo llevarla ahí."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

log = logging.getLogger("acuse.esquema")
MIGRACIONES = Path(__file__).with_name("migraciones")


def _config(engine: Engine | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRACIONES))
    config.attributes["engine"] = engine
    return config


def esperado() -> str | None:
    return ScriptDirectory.from_config(_config()).get_current_head()


def al_dia(engine: Engine) -> bool:
    """¿La base ya tiene el esquema que este código espera? Un pod que contesta que no, no recibe tráfico."""
    with engine.connect() as conexion:
        return MigrationContext.configure(conexion).get_current_revision() == esperado()


def migrar(engine: Engine, paciencia_s: float = 300) -> None:
    """Lleva la base a la última versión. En una instalación nueva la base puede tardar en existir: se le espera."""
    limite = time.monotonic() + paciencia_s
    while True:
        try:
            command.upgrade(_config(engine), "head")
            return
        except OperationalError as exc:
            if time.monotonic() > limite:
                raise
            log.info("la base todavía no contesta (%s); se vuelve a intentar", type(exc.orig).__name__)
            time.sleep(2)


__all__ = ["al_dia", "esperado", "migrar"]
