"""La demo pública (``demo/``) enseña corridas grabadas del servicio, y aquí se cuida que lo sigan siendo.

Para volver a grabarlas, después de revisar por qué cambiaron: ``ACUSE_REGENERAR_DEMO=1 pytest tests/test_demo.py``
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from apoyo import RAIZ_REPO
from apoyo_servicio import pedido
from historias import HISTORIAS, recorrer

DEMO = RAIZ_REPO / "demo"
EVIDENCIA = json.loads((RAIZ_REPO / "docs" / "evidencia" / "evidencia.json").read_text(encoding="utf-8"))


def _grabar() -> str:
    """Una historia por renglón, para que una diferencia se lea."""
    def renglones(confiado: bool) -> str:
        return ",\n".join(json.dumps(h, separators=(",", ":")) for h in recorrer(confiado=confiado)[1])
    return f'{{"confiado":[\n{renglones(True)}\n],"courier":[\n{renglones(False)}\n]}}\n'


@pytest.fixture(scope="module")
def pagina() -> dict:
    node = shutil.which("node")
    if node is None:
        assert not os.environ.get("CI"), "el CI necesita node: sin él nadie compara la página con el programa"
        pytest.skip("sin node no se puede leer lo que cuenta la página")
    salida = subprocess.run([node, str(RAIZ_REPO / "tests" / "demo_en_node.mjs")], capture_output=True, text=True,
                            timeout=60, check=True)
    return json.loads(salida.stdout)


def test_las_historias_de_la_demo_son_las_que_corre_el_servicio():
    archivo = DEMO / "historias.json"
    if os.environ.get("ACUSE_REGENERAR_DEMO"):
        archivo.write_text(_grabar(), encoding="utf-8")
        pytest.fail("demo/historias.json regenerado: revisa el diff y vuelve a correr sin la variable")
    assert archivo.read_text(encoding="utf-8") == _grabar()


def test_la_pagina_encuentra_cada_historia_y_cuenta_lo_mismo_que_el_cuadre(pagina):
    assert pagina["orden"] == list(range(len(HISTORIAS))) == list(range(144))
    for quien, confiado in (("confiado", True), ("courier", False)):
        informe, _ = recorrer(confiado=confiado)
        assert pagina["cuentas"][quien] == {
            "perdidas": sum(tipo == "NO_LLEGO" for tipo, _ in informe.hallazgos),
            "repetidas": informe.cifras["llegaron_mas_de_una_vez"],
        }
    assert pagina["cuentas"]["courier"]["perdidas"] == 0 < pagina["cuentas"]["confiado"]["perdidas"]


def test_la_pagina_dice_lo_mismo_en_los_dos_idiomas_y_tiene_texto_para_cada_paso(pagina):
    es, en = pagina["textos"]["es"], pagina["textos"]["en"]
    huecos = {i: {k: sorted(re.findall(r"\{\w+\}", t)) for k, t in pagina["textos"][i].items()} for i in ("es", "en")}
    assert huecos["es"] == huecos["en"]
    pasos = {p for confiado in (True, False) for h in recorrer(confiado=confiado)[1] for r in h["rondas"] for p in r}
    pedidos = set(re.findall(r'data-t="(\w+)"', (DEMO / "index.html").read_text(encoding="utf-8")))
    assert pedidos and pedidos | pasos <= es.keys() == en.keys()


def test_las_cifras_de_la_demo_son_las_de_la_corrida_guardada_y_las_de_sus_pagos(pagina):
    cuadre = EVIDENCIA["cuentas"]["cuadre"]
    perdido = {m: f"${c / 100:,.2f} {m}" for m, c in cuadre["centavos_que_se_habrian_perdido"].items()}
    for textos in pagina["textos"].values():
        assert f"{cuadre['aceptados']:,}" in textos["corrida_titulo"]
        for cifra in (f" {cuadre['se_habrian_perdido_sin_acuse']}:", *perdido.values()):
            assert cifra in textos["corrida_texto"]
    html = (DEMO / "index.html").read_text(encoding="utf-8")
    comprobante = re.findall(r'<dt data-t="(\w+)"></dt><dd>([\d,]+)</dd>', html)
    assert dict(comprobante) == {
        "aceptados": f"{cuadre['aceptados']:,}", "abonados": f"{cuadre['abonados']:,}",
        "repetidos": f"{cuadre['llegaron_mas_de_una_vez']:,}", "fallas": str(len(EVIDENCIA["fallas"])),
    }
    assert f'datetime="{EVIDENCIA["origen"]["fecha"]}"' in html
    assert cuadre["aceptados"] == cuadre["abonados"] and cuadre["cuadra"]
    programa = (DEMO / "app.mjs").read_text(encoding="utf-8")
    assert f"const IMPORTE = {pedido().importe};" in programa
    assert pedido(12).referencia == "LIQ-0012" and "`LIQ-${String(actual).padStart(4, '0')} " in programa
