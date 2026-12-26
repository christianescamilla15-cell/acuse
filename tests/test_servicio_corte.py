"""El cortacircuitos: con la base caída nadie se queda esperando, y en cuanto vuelve se nota."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError, IntegrityError, InternalError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolAgotado

from acuse.servicio import libro
from acuse.servicio.api import crear_app
from acuse.servicio.base import falta_la_base
from acuse.servicio.corte import CircuitoAbierto, Cortacircuitos

from apoyo_servicio import Escena, ajustes


class Reloj:
    ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def reloj() -> Reloj:
    return Reloj()


def test_tras_una_falla_solo_pasa_una_a_preguntar(reloj):
    corte = Cortacircuitos(0.5, reloj)
    corte.fallo(corte.pasar())
    for _ in range(3):
        with pytest.raises(CircuitoAbierto):
            corte.pasar()

    reloj.ahora += 0.5
    corte.pasar()                               # ésta pregunta y no regresa…
    with pytest.raises(CircuitoAbierto):
        corte.pasar()
    reloj.ahora += 0.5
    paso = corte.pasar()                        # …y aun así, tras otro descanso, pregunta otra
    corte.sirvio(paso)
    assert [corte.pasar() for _ in range(3)] == [reloj.ahora] * 3


def test_se_avisa_una_vez_al_abrir_y_otra_al_volver(reloj, caplog):
    corte = Cortacircuitos(0.5, reloj)
    for _ in range(4):
        corte.fallo(corte.pasar())
        reloj.ahora += 0.5
    for _ in range(3):
        corte.sirvio(corte.pasar())
    assert [r.getMessage().split(":")[0] for r in caplog.records] == [
        "la base no contesta", "la base volvió después de 2.0 s"]


def test_un_desenlace_de_antes_no_cuenta(reloj):
    corte = Cortacircuitos(0.5, reloj)
    colgada = corte.pasar()                     # se queda esperando a la primaria que se murió
    reloj.ahora += 1
    corte.sirvio(corte.pasar())                 # la nueva primaria ya contesta
    reloj.ahora += 1
    corte.fallo(colgada)
    lenta = corte.pasar()                       # sigue cerrado

    reloj.ahora += 1
    corte.fallo(corte.pasar())                  # ahora sí se cayó…
    corte.sirvio(lenta)                         # …y un éxito que empezó antes no lo desmiente
    with pytest.raises(CircuitoAbierto):
        corte.pasar()


def test_con_la_base_caida_la_api_no_pone_a_esperar_a_nadie(reloj, monkeypatch):
    with Escena() as escena:
        api = TestClient(crear_app(escena.fabrica, ajustes(), reloj=escena.reloj, corte=Cortacircuitos(0.5, reloj)))
        api.auth = escena.api.auth
        preguntas, de_verdad = [], libro.aceptar

        def sin_primaria(*_):
            preguntas.append(1)
            raise OperationalError("insert", {}, ConnectionError("la primaria se fue"))

        def pedir(clave: str):
            return api.post("/v1/trabajos", headers={"Idempotency-Key": clave}, json={
                "referencia": "LIQ-1", "importe": "10.00", "moneda": "MXN", "atributos": {"destino": "NORTE"}})

        monkeypatch.setattr(libro, "aceptar", sin_primaria)
        respuestas = [pedir(f"clave-{n:04d}") for n in range(20)]
        assert {(r.status_code, r.json()["error"], r.headers["retry-after"]) for r in respuestas} == {
            (503, "base_no_disponible", "1")}
        assert len(preguntas) == 1, "a la base sólo le preguntó la primera"
        assert "acuse_libro_legible 0.0" in api.get("/metrics").text

        monkeypatch.setattr(libro, "aceptar", de_verdad)
        reloj.ahora += 0.5
        assert [pedir("clave-0001").status_code for _ in range(2)] == [202, 200]
        assert "acuse_libro_legible 1.0" in api.get("/metrics").text


def _error(tipo: type[DBAPIError], sqlstate: str | None) -> DBAPIError:
    origen = RuntimeError("lo que dijo el servidor")
    origen.sqlstate = sqlstate                  # type: ignore[attr-defined]  # así lo entrega psycopg
    return tipo("x", {}, origen)


@pytest.mark.parametrize("exc, falta", [
    (_error(OperationalError, None), True),         # ni siquiera hubo con quién hablar
    (_error(OperationalError, "08006"), True),      # se cortó la conexión
    (_error(OperationalError, "57P01"), True),      # el servidor se está apagando
    (_error(InternalError, "25006"), True),         # ya no es la primaria: sólo lee
    (PoolAgotado("sin conexiones libres"), True),
    (_error(OperationalError, "55P03"), False),     # un candado ocupado
    (_error(OperationalError, "57014"), False),     # una consulta lenta
    (_error(IntegrityError, "23505"), False),
    (ValueError("otra cosa"), False),
])
def test_un_candado_o_una_consulta_lenta_no_abren_el_circuito(exc, falta):
    assert falta_la_base(exc) is falta
