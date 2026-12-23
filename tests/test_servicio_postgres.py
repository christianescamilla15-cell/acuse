"""Lo que sólo se puede probar con varias conexiones a la vez y la base de verdad.

Necesitan un PostgreSQL desechable en ``ACUSE_PRUEBAS_PG``. El CI lo levanta y exige que corran; en una máquina sin él
se omiten diciéndolo. ⚠️ Borran las tablas de esa base.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from acuse.modelo import EstadoEntrega, ahora
from acuse.persistencia import Base, EntregaORM, EventoORM
from acuse.servicio import esquema, libro
from acuse.servicio.ajustes import url_de_sqlalchemy
from acuse.servicio.base import conectar
from acuse.servicio.mensajes import Acuse, Desenlace, RespuestaAcuse, Resultado
from acuse.servicio.tablas import SalidaORM

from apoyo_servicio import RUTAS, pedido


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("ACUSE_PRUEBAS_PG")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("el CI debe correr estas pruebas: falta ACUSE_PRUEBAS_PG")
        pytest.skip("sin PostgreSQL de pruebas (ACUSE_PRUEBAS_PG)")
    engine = conectar(url_de_sqlalchemy(url))
    with engine.begin() as conexion:
        conexion.execute(text("DROP SCHEMA public CASCADE"))
        conexion.execute(text("CREATE SCHEMA public"))
    esquema.migrar(engine, paciencia_s=20)
    yield engine
    engine.dispose()


@pytest.fixture
def fabrica(engine):
    with engine.begin() as conexion:
        conexion.execute(text("TRUNCATE entregas, corridas, eventos, salidas"))
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_las_migraciones_dejan_el_mismo_esquema_que_el_codigo(engine):
    assert esquema.al_dia(engine)
    with engine.connect() as conexion:
        contexto = MigrationContext.configure(conexion, opts={"compare_type": True})
        assert compare_metadata(contexto, Base.metadata) == []


def test_la_version_anterior_trabaja_sobre_la_base_de_una_mas_nueva(engine, fabrica):
    """Regresar de versión es esto: la base ya tiene una columna que este código no conoce, y todo tiene que seguir."""
    with engine.begin() as conexion:
        conexion.execute(text("ALTER TABLE salidas ADD COLUMN prioridad integer"))
        conexion.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    try:
        esquema.migrar(engine, paciencia_s=1)
        assert esquema.al_dia(engine) and esquema.actual(engine) == "9999"
        with fabrica() as ses:
            entrega = libro.aceptar(ses, pedido(), RUTAS, ahora()).entrega_id
            assert libro.consultar(ses, entrega) is not None
    finally:
        with engine.begin() as conexion:
            conexion.execute(text("ALTER TABLE salidas DROP COLUMN prioridad"))
            conexion.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": esquema.esperado()})


def test_toda_espera_tiene_tope_menos_la_consulta_de_una_migracion(engine):
    with engine.connect() as conexion:
        puestos = conexion.connection.driver_connection.info.get_parameters()
        assert puestos | {"keepalives_idle": "5", "tcp_user_timeout": "3000", "connect_timeout": "2"} == puestos
        assert [conexion.scalar(text(f"SHOW {t}")) for t in ("statement_timeout", "lock_timeout")] == ["5s", "3s"]
    para_migrar = conectar(url_de_sqlalchemy(os.environ["ACUSE_PRUEBAS_PG"]), consulta_ms=0)
    with para_migrar.connect() as conexion:
        assert [conexion.scalar(text(f"SHOW {t}")) for t in ("statement_timeout", "lock_timeout")] == ["0", "3s"]
    para_migrar.dispose()


@contextmanager
def _exigiendo_una_replica_que_no_existe(engine):
    """Como cuando la primaria se queda sola: todo COMMIT que haya escrito algo espera."""
    def poner(valor: str) -> None:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conexion:
            conexion.execute(text(f"ALTER SYSTEM SET synchronous_standby_names = '{valor}'"))
            conexion.execute(text("SELECT pg_reload_conf()"))
        time.sleep(0.5)             # cada proceso del servidor lo relee por su cuenta
    poner("ninguna")
    try:
        yield
    finally:
        poner("")


def test_ni_la_primera_vez_ni_al_repetir_se_oye_un_si_sin_otra_instancia_que_lo_tenga(engine, fabrica):
    def pedir(n: int):
        with fabrica() as ses:
            return libro.aceptar(ses, pedido(n), RUTAS, ahora())
    pedir(1)
    with ThreadPoolExecutor(2) as hilos:
        with _exigiendo_una_replica_que_no_existe(engine):
            repetida, nueva = hilos.submit(pedir, 1), hilos.submit(pedir, 2)
            terminadas, _ = wait([repetida, nueva], timeout=2)
        assert terminadas == set(), "contestó sin que nadie más lo tuviera"
        assert (repetida.result(timeout=10).nueva, nueva.result(timeout=10).nueva) == (False, True)


def test_el_indice_de_pendientes_solo_guarda_lo_abierto(engine):
    with engine.connect() as conexion:
        definicion = conexion.scalar(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_salidas_pendientes'"))
    assert definicion.endswith("WHERE abierta")


def test_veinte_peticiones_simultaneas_con_la_misma_clave_son_una_entrega(fabrica):
    salida = threading.Barrier(20)

    def pedirlo(_):
        with fabrica() as ses:
            salida.wait()
            return libro.aceptar(ses, pedido(), RUTAS, ahora())
    with ThreadPoolExecutor(20) as hilos:
        respuestas = list(hilos.map(pedirlo, range(20)))
    assert len({r.entrega_id for r in respuestas}) == 1
    assert sum(r.nueva for r in respuestas) == 1


def test_dos_despachadores_a_la_vez_nunca_toman_la_misma(fabrica):
    with fabrica() as ses:
        for n in range(60):
            libro.aceptar(ses, pedido(n), RUTAS, ahora())
    with fabrica() as bloquea:
        # Uno tiene filas tomadas y no ha confirmado: el otro no se forma detrás de él, toma las siguientes.
        tomadas = set(bloquea.scalars(
            select(SalidaORM.entrega_id).order_by(SalidaORM.proximo_intento).limit(20).with_for_update()))
        with fabrica() as ses:
            _, envios = libro.tomar(ses, canal=None, quien="b", lote=60, arriendo_s=30, momento=ahora())
    assert len(envios) == 40 and tomadas.isdisjoint(e.entrega_id for e in envios)


def test_despachar_y_acusar_a_la_vez_termina_sin_bloqueos_y_con_una_de_cada(fabrica):
    """Cuatro despachadores y cuatro receptores sobre las mismas filas: cada entrega se cierra una sola vez."""
    total = 400
    with fabrica() as ses:
        for n in range(total):
            libro.aceptar(ses, pedido(n), RUTAS, ahora())
    por_acusar: list[tuple[str, str]] = []
    candado, listo = threading.Lock(), threading.Event()
    cerradas: list[str] = []

    def despachar(quien):
        while not listo.is_set():
            with fabrica() as ses:
                arriendo, envios = libro.tomar(ses, canal=None, quien=quien, lote=25, arriendo_s=30, momento=ahora())
            if not envios:
                listo.wait(0.01)
                continue
            with candado:      # el receptor puede acusar ANTES de que se asiente el envío
                por_acusar.extend((e.entrega_id, e.carga.decode()) for e in envios)
            with fabrica() as ses:
                libro.asentar(ses, arriendo, {e.entrega_id: Resultado(Desenlace.DEPOSITADO, ahora()) for e in envios},
                              rutas=RUTAS, retroceso=lambda _: 1.0)

    huellas = {pedido(n).carga: pedido(n).huella for n in range(total)}

    def acusar(_):
        while not listo.is_set():
            with candado:
                lote, por_acusar[:] = por_acusar[:40], por_acusar[40:]
            if not lote:
                listo.wait(0.01)
                continue
            lote.reverse()     # en el orden contrario al que se tomaron: si no hubiera un orden único, aquí se traban
            with fabrica() as ses:
                respuestas = libro.acusar(ses, "banco-norte", [Acuse(i, huellas[c]) for i, c in lote], ahora())
            with candado:
                cerradas.extend(a.entrega_id for a, r, _ in respuestas if r is RespuestaAcuse.ACUSADA)
                por_acusar.extend(p for p, (_, r, _) in zip(lote, respuestas, strict=True)
                                  if r is RespuestaAcuse.AUN_NO_ENVIADA)
                if len(cerradas) >= total:
                    listo.set()

    limite = threading.Timer(60, listo.set)
    limite.start()
    with ThreadPoolExecutor(8) as hilos:
        tareas = [hilos.submit(despachar, f"d{i}") for i in range(4)] + [hilos.submit(acusar, i) for i in range(4)]
        for tarea in tareas:
            tarea.result()      # un bloqueo mutuo saldría aquí como error de la base
    limite.cancel()

    assert len(cerradas) == len(set(cerradas)) == total
    with fabrica() as ses:
        assert ses.scalar(select(func.count()).where(EntregaORM.estado == EstadoEntrega.ACUSADO)) == total
        assert ses.scalar(select(func.count()).where(EventoORM.tipo == "acusado")) == total
        assert libro.pendientes(ses, ahora()) == []


def test_lo_que_se_deja_a_medias_lo_termina_otro(fabrica):
    with fabrica() as ses:
        entrega = libro.aceptar(ses, pedido(), RUTAS, ahora()).entrega_id
        libro.tomar(ses, canal=None, quien="muere", lote=1, arriendo_s=30, momento=ahora())
        assert libro.tomar(ses, canal=None, quien="otro", lote=1, arriendo_s=30, momento=ahora())[1] == []
        _, envios = libro.tomar(
            ses, canal=None, quien="otro", lote=1, arriendo_s=30, momento=ahora() + timedelta(seconds=31))
    assert [e.entrega_id for e in envios] == [entrega]
