"""Las alarmas y el tablero contra lo que el servicio publica de verdad.

Una alarma puede estar bien escrita y mirar una medida que ya no existe: nunca suena, y nadie nota que no suena. Las
pruebas con series inventadas (promtool, en plataforma/observabilidad/reglas_prueba.yaml) no ven ese caso, porque ahí
la serie la inventa quien escribió la alarma. Aquí se cruza contra el servicio.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from acuse.servicio.medidas import Medidas

from apoyo_servicio import Escena

RAIZ = Path(__file__).resolve().parents[1]
CARPETA = RAIZ / "plataforma" / "observabilidad"
GRUPOS = yaml.safe_load((CARPETA / "reglas.yaml").read_text(encoding="utf-8"))["groups"]
REGLAS = [r for g in GRUPOS for r in g["rules"]]
ALARMAS = {r["alert"]: r for r in REGLAS if "alert" in r}
TABLERO = json.loads((CARPETA / "tablero.json").read_text(encoding="utf-8"))

MEDIDA = re.compile(r"\bacuse_[a-z_]+")
FILTRO = re.compile(r'(\bacuse_[a-z_]+)\{([^}]*)\}')


def _publicado() -> str:
    """Lo que publican juntos la API y un despachador que ya mandó algo."""
    with Escena() as escena:
        api = escena.api.get("/metrics").text
    despachador = Medidas()
    despachador.envios.labels("banco-norte", "depositado").inc()
    return api + despachador.texto().decode()


def _consultas() -> list[str]:
    return [r["expr"] for r in REGLAS] + [o["expr"] for panel in TABLERO["panels"] for o in panel["targets"]]


def test_alarmas_y_tablero_miran_medidas_que_existen():
    texto = _publicado()
    series = {linea.split("{")[0].split(" ")[0] for linea in texto.splitlines() if not linea.startswith("#")}
    # Estas dos sólo tienen filas cuando hay algo pendiente o la base contesta: se buscan por su declaración.
    series |= {linea.split()[2] for linea in texto.splitlines() if linea.startswith("# TYPE")}
    pedidas = {m for consulta in _consultas() for m in MEDIDA.findall(consulta)}
    assert pedidas, "sin consultas no se está probando nada"
    assert pedidas - series == set(), "nadie publica esto: la alarma nunca sonaría"

    # Y el valor exacto de cada etiqueta con «=»: «30» y «30.0» son dos series distintas.
    for consulta in _consultas():
        for medida, etiquetas in FILTRO.findall(consulta):
            for nombre, valor in re.findall(r'(\w+)="([^"]+)"', etiquetas):
                if nombre == "moneda":
                    continue          # sale de los datos, no del código
                patron = rf'^{medida}\{{[^}}]*\b{nombre}="{re.escape(valor)}"'
                assert re.search(patron, texto, re.M), f"{medida} no se publica con {nombre}={valor!r}"


def test_toda_alarma_se_prueba_sonando():
    pruebas = yaml.safe_load((CARPETA / "reglas_prueba.yaml").read_text(encoding="utf-8"))["tests"]
    suenan = {a["alertname"] for p in pruebas for a in p.get("alert_rule_test", []) if a["exp_alerts"]}
    callan = {a["alertname"] for p in pruebas for a in p.get("alert_rule_test", []) if not a["exp_alerts"]}
    assert suenan == set(ALARMAS)
    # Las lentas son la red de abajo: lo que se exige es que las que despiertan a alguien sepan callarse.
    despiertan = {n for n, r in ALARMAS.items() if r["labels"]["atender"] == "ahora"}
    assert despiertan <= callan


@pytest.mark.parametrize("nombre", sorted(ALARMAS))
def test_toda_alarma_dice_que_hacer_y_el_runbook_lo_explica(nombre):
    notas = ALARMAS[nombre]["annotations"]
    assert notas["resumen"]
    seccion = re.search(r"RUNBOOK\.md, «([^»]+)»", notas["que_hacer"])
    assert seccion, "una alarma sin instrucciones sólo reparte el susto"
    titulos = re.findall(r"^#+ (.+)$", (RAIZ / "RUNBOOK.md").read_text(encoding="utf-8"), re.M)
    assert seccion[1] in titulos
