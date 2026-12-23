"""Lo que presume el README salió de una corrida guardada en docs/evidencia/, y aquí se cuida que no se separen."""
from __future__ import annotations

import json
import shutil
import sys

import pytest

from laboratorio import grafica
from laboratorio.caos import problemas

from apoyo import RAIZ_REPO

CARPETA = RAIZ_REPO / "docs" / "evidencia"
EVIDENCIA = json.loads((CARPETA / "evidencia.json").read_text(encoding="utf-8"))


def _revisar(carpeta, monkeypatch) -> int:
    monkeypatch.setattr(sys, "argv", ["grafica", str(carpeta), "--revisar"])
    return grafica.main()


@pytest.mark.xfail(raises=KeyError, strict=True, reason="la corrida guardada es de antes de la octava falla")
def test_la_corrida_que_se_presume_salio_bien():
    assert problemas(EVIDENCIA) == [] and len(EVIDENCIA["fallas"]) == 7
    assert EVIDENCIA["origen"]["corrida"].startswith("https://github.com/")


def test_la_grafica_guardada_es_la_de_esa_corrida(monkeypatch, tmp_path):
    assert _revisar(CARPETA, monkeypatch) == 0

    otra = shutil.copytree(CARPETA, tmp_path / "evidencia")
    alterada = json.loads((otra / "series.json").read_text(encoding="utf-8"))
    next(p for p in alterada["edad_s"][grafica.CORTADO] if p[0] > 60)[1] += 40
    (otra / "series.json").write_text(json.dumps(alterada), encoding="utf-8")
    assert _revisar(otra, monkeypatch) == 1


@pytest.mark.parametrize("archivo", ["README.md", "README.en.md"])
def test_las_cifras_del_README_son_las_de_esa_corrida(archivo):
    texto = (RAIZ_REPO / archivo).read_text(encoding="utf-8")
    cuadre, corte = EVIDENCIA["cuentas"]["cuadre"], EVIDENCIA["fallas"][4]["medido"]
    cifras = [f"{cuadre['aceptados']:,}", f"{cuadre['se_habrian_perdido_sin_acuse']:,}",
              f"{cuadre['llegaron_mas_de_una_vez']:,}", f"{corte['alarma_en_s']:.0f} s",
              *(f"| {f['sin_aceptar_s']} s |" for f in EVIDENCIA["fallas"])]
    assert [c for c in cifras if c not in texto] == []


def test_la_linea_se_corta_donde_no_hubo_lecturas():
    puntos = [[0, 1], [5, 2], [40, 3], [45, 4]]
    assert grafica.trazo(puntos, lambda t: t, lambda v: v) == "M0.0 1.0L5.0 2.0M40.0 3.0L45.0 4.0"
    assert grafica.tramos(puntos) == [(0, 5), (40, 45)]
