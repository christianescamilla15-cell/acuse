"""El esquema de la base: a qué versión debe estar, si ya está, y cómo llevarla ahí.

**Las migraciones sólo agregan** (lo revisa ``tests/test_servicio_esquema.py``). De eso depende poder regresar: la
versión anterior del código encuentra en la base de la nueva todo lo que usa, y lo que no conoce no le estorba.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from acuse.servicio.base import TABLA_OCUPADA, codigo, falta_la_base

log = logging.getLogger("acuse.esquema")
MIGRACIONES = Path(__file__).with_name("migraciones")


def _config(engine: Engine | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRACIONES))
    config.attributes["engine"] = engine
    return config


def esperado() -> str | None:
    return ScriptDirectory.from_config(_config()).get_current_head()


def actual(engine: Engine) -> str | None:
    with engine.connect() as conexion:
        return MigrationContext.configure(conexion).get_current_revision()


def de_una_mas_nueva(version: str | None) -> bool:
    """Una versión que este código no conoce la puso uno más nuevo: la base va adelante, no atrás."""
    conocidas = {r.revision for r in ScriptDirectory.from_config(_config()).walk_revisions()}
    return version is not None and version not in conocidas


def al_dia(engine: Engine) -> bool:
    """¿La base tiene todo lo que este código usa? Un pod que contesta que no, no recibe tráfico."""
    version = actual(engine)
    return version == esperado() or de_una_mas_nueva(version)


def migrar(engine: Engine, paciencia_s: float = 240) -> None:
    """Lleva la base a la última versión.

    Insiste sólo en lo que se quita esperando: que la base todavía no exista (en una instalación nueva tarda) o que
    alguien esté usando la tabla. Cualquier otro error sale a la primera, para que el despliegue lo diga pronto.
    """
    limite = time.monotonic() + paciencia_s
    while True:
        try:
            version = actual(engine)
            if de_una_mas_nueva(version):
                log.info("la base ya está en %s, de una versión más nueva que ésta: no hay nada que migrar", version)
                return
            command.upgrade(_config(engine), "head")
            return
        except DBAPIError as exc:
            pasajero = falta_la_base(exc) or codigo(exc) == TABLA_OCUPADA
            if not pasajero or time.monotonic() > limite:
                raise
            log.info("la base todavía no se deja (%s); se vuelve a intentar", type(exc.orig).__name__)
            time.sleep(2)


__all__ = ["actual", "al_dia", "de_una_mas_nueva", "esperado", "migrar"]
