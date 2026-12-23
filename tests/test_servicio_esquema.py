"""El esquema va y viene con el código: una versión anterior tiene que poder trabajar con la base de una más nueva."""
from __future__ import annotations

import ast

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.pool import StaticPool

from acuse.servicio import esquema


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    yield engine
    engine.dispose()


def _dejar_en(engine, version: str) -> None:
    with engine.begin() as conexion:
        conexion.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": version})


def test_una_base_vacia_no_esta_al_dia_y_migrar_la_deja_lista(engine):
    assert not esquema.al_dia(engine)
    esquema.migrar(engine)
    assert esquema.al_dia(engine) and esquema.actual(engine) == esquema.esperado()


def test_la_version_anterior_atiende_y_migra_sobre_la_base_de_una_mas_nueva(engine, caplog):
    """Es lo que pasa al regresar: la base ya avanzó, y la imagen que vuelve no conoce esa versión."""
    esquema.migrar(engine)
    _dejar_en(engine, "9999")
    assert esquema.al_dia(engine), "si contestara que no, ningún pod de la versión anterior volvería a atender"
    caplog.set_level("INFO")
    esquema.migrar(engine)
    assert esquema.actual(engine) == "9999", "ni la toca ni la regresa"
    assert "más nueva" in caplog.text


def _error(tipo, sqlstate):
    origen = RuntimeError("lo que dijo el servidor")
    origen.sqlstate = sqlstate                  # type: ignore[attr-defined]  # así lo entrega psycopg
    return tipo("alter table", {}, origen)


@pytest.mark.parametrize("pasajero", [
    _error(OperationalError, None),             # todavía no hay con quién hablar
    _error(OperationalError, "57P03"),          # está arrancando
    _error(OperationalError, "55P03"),          # alguien está usando la tabla
], ids=["no contesta", "arrancando", "ocupada"])
def test_migrar_insiste_en_lo_que_se_quita_esperando(engine, monkeypatch, pasajero):
    respuestas = [pasajero, pasajero, None]

    def subir(*_):
        if (r := respuestas.pop(0)) is not None:
            raise r
    monkeypatch.setattr(command, "upgrade", subir)
    monkeypatch.setattr(esquema.time, "sleep", lambda _: None)
    esquema.migrar(engine)
    assert respuestas == []


@pytest.mark.parametrize("definitivo", [
    _error(ProgrammingError, "42P07"), _error(OperationalError, "57014"), _error(OperationalError, "53100"),
], ids=["ya existe", "cancelada", "disco lleno"])
def test_migrar_no_esconde_un_error_detras_de_cuatro_minutos_de_espera(engine, monkeypatch, definitivo):
    monkeypatch.setattr(command, "upgrade", lambda *_: (_ for _ in ()).throw(definitivo))
    monkeypatch.setattr(esquema.time, "sleep", lambda _: pytest.fail("no tenía caso esperar"))
    with pytest.raises(type(definitivo)):
        esquema.migrar(engine)


# ------------------------------------------------------------------------------------------- sólo agregan, de verdad

AGREGAR = {"create_table", "create_index", "add_column"}


def estorbos(codigo: str) -> list[str]:
    """Lo que una migración hace y a la versión anterior del código le estorbaría."""
    hallados = []
    for funcion in ast.parse(codigo).body:
        if not (isinstance(funcion, ast.FunctionDef) and funcion.name == "upgrade"):
            continue            # `downgrade` sí quita: es para desarrollo, y nadie la corre en un ambiente
        for nodo in ast.walk(funcion):
            if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                    and isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "op"):
                continue
            opciones = {k.arg: ast.unparse(k.value) for k in nodo.keywords}
            if nodo.func.attr not in AGREGAR:
                hallados.append(f"op.{nodo.func.attr}: no es agregar")
            elif nodo.func.attr == "create_index" and opciones.get("unique") == "True":
                hallados.append("op.create_index(unique=True): puede rechazar lo que la anterior sí guarda")
            elif nodo.func.attr == "add_column":
                columna = {k.arg: ast.unparse(k.value) for k in nodo.args[1].keywords}      # type: ignore[attr-defined]
                if columna.get("nullable") == "False" and "server_default" not in columna:
                    hallados.append("op.add_column obligatoria y sin valor: la anterior no sabe llenarla")
    return hallados


@pytest.mark.parametrize("instruccion, cuantos", [
    ('op.add_column("salidas", sa.Column("prioridad", sa.Integer))', 0),
    ('op.add_column("salidas", sa.Column("prioridad", sa.Integer, nullable=False, server_default="0"))', 0),
    ('op.create_index("ix_x", "salidas", ["moneda"])', 0),
    ('op.add_column("salidas", sa.Column("prioridad", sa.Integer, nullable=False))', 1),
    ('op.drop_column("salidas", "huella")', 1),
    ('op.alter_column("salidas", "huella", new_column_name="suma")', 1),
    ('op.execute("UPDATE salidas SET abierta = false")', 1),
    ('op.create_index("ix_x", "salidas", ["moneda"], unique=True)', 1),
])
def test_el_revisor_de_migraciones_distingue_agregar_de_cambiar(instruccion, cuantos):
    assert len(estorbos(f"def upgrade():\n    {instruccion}\n\n\ndef downgrade():\n    op.drop_table('x')")) == cuantos


def test_despues_de_la_primera_las_migraciones_solo_agregan():
    versiones = sorted((esquema.MIGRACIONES / "versions").glob("v*.py"))
    assert versiones[0].name == "v0001_inicial.py", "la primera no tiene versión anterior a la cual estorbarle"
    assert [(v.name, e) for v in versiones[1:] for e in estorbos(v.read_text(encoding="utf-8"))] == []
