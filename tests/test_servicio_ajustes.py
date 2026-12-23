"""Un proceso con una configuración imposible no arranca, y dice por qué."""
from __future__ import annotations

import json

import pytest

from acuse.ruteo import SinRutaAplicable
from acuse.servicio.ajustes import AjusteInvalido, Ajustes, Rutas, leer_llaves, url_de_sqlalchemy

from apoyo_servicio import LLAVE, LLAVES, RUTAS, ajustes

RUTAS_JSON = {
    "canales": {"banco-norte": {"url": "http://banco/v1", "plazo_acuse_s": 10}},
    "reglas": [{"nombre": "al-norte", "canal": "banco-norte", "cuando": {"destino": "NORTE"}, "prioridad": 10}],
}


@pytest.fixture
def entorno(tmp_path) -> dict[str, str]:
    rutas, llaves = tmp_path / "rutas.json", tmp_path / "llaves"
    rutas.write_text(json.dumps(RUTAS_JSON), encoding="utf-8")
    llaves.mkdir()
    (llaves / "banco-norte").write_bytes(LLAVE + b"\n")         # casi todo lo que escribe un archivo le deja un renglón
    (llaves / "..data").mkdir()                                 # Kubernetes deja aquí lo suyo
    return {"ACUSE_BD": "postgresql://u:c@bd/app", "ACUSE_RUTAS": str(rutas), "ACUSE_LLAVES_ACUSES": str(llaves),
            "ACUSE_CANAL": "banco-norte", "HOSTNAME": "despachador-abc"}


def test_los_ajustes_salen_del_entorno(entorno):
    a = Ajustes.desde_entorno({**entorno, "ACUSE_LOTE": "10", "ACUSE_ARRIENDO_S": "15"})
    assert (a.canal, a.lote, a.arriendo_s) == ("banco-norte", 10, 15.0)
    assert (a.quien, a.llaves_acuses) == ("despachador-abc", {"banco-norte": LLAVE})
    assert LLAVE.decode() not in repr(a), "un error que imprima los ajustes no debe imprimir las llaves"
    assert a.bd == "postgresql+psycopg://u:c@bd/app", "el operador entrega postgresql:// y falta el controlador"
    assert url_de_sqlalchemy("sqlite:///x.db") == "sqlite:///x.db"


@pytest.mark.parametrize("cambio, motivo", [
    ({"ACUSE_BD": ""}, "Falta ACUSE_BD"),
    ({"ACUSE_RUTAS": " "}, "Falta ACUSE_RUTAS"),
    ({"ACUSE_LOTE": "muchas"}, "no es un número"),
    ({"ACUSE_LOTE": "0"}, "al menos 1"),
    ({"ACUSE_CANAL": "banco-este"}, "no está en el archivo de rutas"),
])
def test_lo_imposible_no_arranca(entorno, cambio, motivo):
    with pytest.raises(AjusteInvalido, match=motivo):
        Ajustes.desde_entorno({**entorno, **cambio})


@pytest.mark.parametrize("llaves, motivo", [
    ({}, "banco-norte, banco-sur"),
    ({"banco-norte": LLAVE}, "confirmar lo que se le mande a: banco-sur"),
    ({"banco-norte": LLAVE, "banco-sur": b"corta"}, "32 bytes. Más corta: banco-sur"),
    ({"banco-norte": LLAVE, "banco-sur": LLAVE}, "la misma llave"),
])
def test_cada_receptor_necesita_su_propia_llave(tmp_path, llaves, motivo):
    for nombre, llave in LLAVES.items():
        (tmp_path / nombre).write_bytes(llave)
    assert leer_llaves(tmp_path, RUTAS.canales) == LLAVES
    for nombre in LLAVES:
        (tmp_path / nombre).unlink()
    for nombre, llave in llaves.items():
        (tmp_path / nombre).write_bytes(llave)
    with pytest.raises(AjusteInvalido, match=motivo):
        leer_llaves(tmp_path, RUTAS.canales)


def test_el_arriendo_tiene_que_alcanzar_aunque_el_receptor_agote_todas_sus_esperas():
    """Conectar, escribir y contestar tienen cada uno su espera de 3 s: un envío puede tardar 9, no 3."""
    ajustes(lote=20, hilos=10, espera_http_s=3, arriendo_s=18.1)          # 2 tandas de 9 s
    with pytest.raises(AjusteInvalido, match="2 tandas de 9 s"):
        ajustes(lote=20, hilos=10, espera_http_s=3, arriendo_s=18)
    with pytest.raises(AjusteInvalido, match="3 tandas"):
        ajustes(lote=21, hilos=10, espera_http_s=3, arriendo_s=20)


@pytest.mark.parametrize("datos, motivo", [
    ({**RUTAS_JSON, "canales": {}}, "canales que nadie declaró: banco-norte"),
    ({**RUTAS_JSON, "canales": {"banco-norte": {"url": "banco:8000", "plazo_acuse_s": 10}}}, "dirección HTTP"),
    ({**RUTAS_JSON, "canales": {"banco-norte": {"url": "http://banco", "plazo_acuse_s": 0}}}, "mayor que cero"),
    ({**RUTAS_JSON, "canales": {"banco-norte": {"url": "http://banco"}}}, "no se entiende"),
    ({"canales": []}, "no se entiende"),
    ([], "no se entiende"),
])
def test_las_rutas_incompletas_se_rechazan_al_leerlas(datos, motivo):
    with pytest.raises(AjusteInvalido, match=motivo):
        Rutas.desde_json(json.dumps(datos))


def test_el_servicio_tampoco_tiene_canal_por_omision():
    assert RUTAS.resolver("LIQ-1", {"destino": "SUR"}).nombre == "banco-sur"
    with pytest.raises(SinRutaAplicable):
        RUTAS.resolver("LIQ-1", {"destino": "OESTE"})
