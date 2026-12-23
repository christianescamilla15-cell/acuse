"""Entorno de Alembic. El engine lo pone quien llama (acuse.servicio.esquema): aquí no se leen credenciales."""
from alembic import context

from acuse.servicio.tablas import SalidaORM

with context.config.attributes["engine"].connect() as conexion:
    # Es la metadata de todo el esquema; pedirla por aquí garantiza que `salidas` ya se registró en ella.
    context.configure(connection=conexion, target_metadata=SalidaORM.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
