"""Un proceso con una configuración imposible no arranca, y dice por qué."""
from __future__ import annotations

import json

import pytest

from acuse.ruteo import SinRutaAplicable
from acuse.servicio.ajustes import AjusteInvalido, Ajustes, Rutas, url_de_sqlalchemy

from apoyo_servicio import LLAVE, RUTAS, ajustes

RUTAS_JSON = {
    "canales": {"banco-norte": {"url": "http://banco/v1", "plazo_acuse_s": 10}},
    "reglas": [{"nombre": "al-norte", "canal": "banco-norte", "cuando": {"destino": "NORTE"}, "prioridad": 10}],
}


@pytest.fixture
def entorno(tmp_path) -> dict[str, str]:
    rutas = tmp_path / "rutas.json"
    rutas.write_text(json.dumps(RUTAS_JSON), encoding="utf-8")
    return {"ACUSE_BD": "postgresql://u:c@bd/app", "ACUSE_RUTAS": str(rutas), "ACUSE_LLAVE_ACUSES": LLAVE.decode(),
            "ACUSE_CANAL": "banco-norte", "HOSTNAME": "despachador-abc"}


def test_los_ajustes_salen_del_entorno(entorno):
    a = Ajustes.desde_entorno({**entorno, "ACUSE_LOTE": "20", "ACUSE_ARRIENDO_S": "15"})
    assert (a.canal, a.lote, a.arriendo_s) == ("banco-norte", 20, 15.0)
    assert (a.quien, a.llave_acuses) == ("despachador-abc", LLAVE)
    assert a.bd == "postgresql+psycopg://u:c@bd/app", "el operador entrega postgresql:// y falta el controlador"
    assert url_de_sqlalchemy("sqlite:///x.db") == "sqlite:///x.db"


@pytest.mark.parametrize("cambio, motivo", [
    ({"ACUSE_BD": ""}, "Falta ACUSE_BD"),
    ({"ACUSE_RUTAS": " "}, "Falta ACUSE_RUTAS"),
    ({"ACUSE_LOTE": "muchas"}, "no es un número"),
    ({"ACUSE_LOTE": "0"}, "al menos 1"),
    ({"ACUSE_CANAL": "banco-este"}, "no está en el archivo de rutas"),
    ({"ACUSE_LLAVE_ACUSES": "corta"}, "32 bytes"),
])
def test_lo_imposible_no_arranca(entorno, cambio, motivo):
    with pytest.raises(AjusteInvalido, match=motivo):
        Ajustes.desde_entorno({**entorno, **cambio})


def test_el_arriendo_tiene_que_alcanzar_para_el_peor_caso_del_lote():
    ajustes(lote=40, hilos=10, espera_http_s=3, arriendo_s=12.1)          # 4 tandas de 3 s
    with pytest.raises(AjusteInvalido, match="4 tandas de 3 s"):
        ajustes(lote=40, hilos=10, espera_http_s=3, arriendo_s=12)
    with pytest.raises(AjusteInvalido, match="5 tandas"):
        ajustes(lote=41, hilos=10, espera_http_s=3, arriendo_s=15)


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
