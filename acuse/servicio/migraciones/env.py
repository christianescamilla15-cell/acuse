"""Entorno de Alembic. El engine lo pone quien llama (acuse.servicio.esquema): aquí no se leen credenciales."""
from alembic import context

import acuse.servicio.tablas  # noqa: F401 - registra la tabla `salidas` en la misma metadata
from acuse.persistencia import Base

with context.config.attributes["engine"].connect() as conexion:
    context.configure(connection=conexion, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
