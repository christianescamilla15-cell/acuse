"""La demo pública (``demo/``) enseña corridas grabadas del servicio, y aquí se cuida que lo sigan siendo.

Un Chrome sin ventana la visita como una persona: marca las 144 combinaciones y lee lo que quedó a la vista.
Para volver a grabarlas, después de revisar por qué cambiaron: ``ACUSE_REGENERAR_DEMO=1 pytest tests/test_demo.py``
"""
from __future__ import annotations

import json
import os
import re
import shutil

import pytest

import navegador
from apoyo import RAIZ_REPO
from apoyo_servicio import pedido
from historias import HISTORIAS, recorrer

DEMO = RAIZ_REPO / "demo"
EVIDENCIA = json.loads((RAIZ_REPO / "docs" / "evidencia" / "evidencia.json").read_text(encoding="utf-8"))
VISITA = (RAIZ_REPO / "tests" / "visita_demo.js").read_text(encoding="utf-8") + "visitarDemo()"


def _grabar() -> str:
    """Una historia por renglón, para que una diferencia se lea."""
    def renglones(confiado: bool) -> str:
        return ",\n".join(json.dumps(h, separators=(",", ":")) for h in recorrer(confiado=confiado)[1])
    return f'{{"confiado":[\n{renglones(True)}\n],"courier":[\n{renglones(False)}\n]}}\n'


@pytest.fixture(scope="module")
def visitar(tmp_path_factory):
    if navegador.CHROME is None:
        assert not os.environ.get("CI"), "el CI necesita Chrome: sin él nadie compara la página con el servicio"
        pytest.skip("sin Chrome no se puede ver la demo")
    return lambda consulta, carpeta=DEMO: navegador.visitar(
        carpeta, consulta, VISITA, tmp_path_factory.mktemp("chrome"))


@pytest.fixture(scope="module", params=["es", "en"])
def pagina(request, visitar) -> dict:
    vista, errores = visitar(f"?lang={request.param}")
    assert errores == [] and vista["idioma"] == request.param
    return vista


def test_las_historias_de_la_demo_son_las_que_corre_el_servicio():
    archivo = DEMO / "historias.json"
    if os.environ.get("ACUSE_REGENERAR_DEMO"):
        archivo.write_text(_grabar(), encoding="utf-8")
        pytest.fail("demo/historias.json regenerado: revisa el diff y vuelve a correr sin la variable")
    assert archivo.read_text(encoding="utf-8") == _grabar()


def test_la_pagina_ensena_cada_historia_como_la_corrio_el_servicio(pagina):
    textos = pagina["textos"][pagina["idioma"]]
    emisores = [recorrer(confiado=confiado) for confiado in (True, False)]
    assert len(pagina["historias"]) == len(HISTORIAS) == 144
    for i, (*tiras, estado) in enumerate(pagina["historias"]):
        importe = f"${pedido(i).importe:,.2f}"
        for tira, (_, vistas) in zip(tiras, emisores, strict=True):
            llego = vistas[i]["veces"] > 0
            assert tira == [f"{pedido(i).referencia}  {importe}", textos["llego" if llego else "perdido"],
                            importe if llego else "$0.00", sum(map(len, vistas[i]["rondas"]))]
        perdido = tiras[0][1] == textos["perdido"]
        frase = textos["estado_inicio" if i == 0 else "estado_perdido" if perdido else "estado_llego"]
        assert re.fullmatch(re.escape(frase).replace(r"\{envios\}", r"(?!undefined)[a-z ]+"), estado)
    assert pagina["botones"] == [textos[t] for t in ("llego", "perdido", "perdido", "perdido")]


def test_la_pagina_cuenta_lo_mismo_que_el_cuadre(pagina):
    perdidas_por_emisor = []
    for mapa, confiado in zip(pagina["mapas"], (True, False), strict=True):
        informe, _ = recorrer(confiado=confiado)
        perdidas = sum(tipo == "NO_LLEGO" for tipo, _ in informe.hallazgos)
        repetidas = informe.cifras["llegaron_mas_de_una_vez"]
        frase = pagina["textos"][pagina["idioma"]]["todas_repetidas"].replace("{n}", str(repetidas))
        assert mapa == [str(perdidas), frase, len(HISTORIAS) - perdidas - repetidas, perdidas, repetidas]
        perdidas_por_emisor.append(perdidas)
    assert perdidas_por_emisor[0] > 0 == perdidas_por_emisor[1]


def test_la_pagina_dice_lo_mismo_en_los_dos_idiomas_y_tiene_texto_para_cada_paso(pagina):
    es, en = pagina["textos"]["es"], pagina["textos"]["en"]
    huecos = {i: {k: sorted(re.findall(r"\{\w+\}", t)) for k, t in pagina["textos"][i].items()} for i in ("es", "en")}
    assert huecos["es"] == huecos["en"]
    pasos = {p for confiado in (True, False) for h in recorrer(confiado=confiado)[1] for r in h["rondas"] for p in r}
    assert pasos <= es.keys() == en.keys()
    assert pagina["pedidos"] and all(texto == pagina["textos"][pagina["idioma"]][t] for t, texto in pagina["pedidos"])


def test_un_idioma_que_no_existe_no_deja_la_pagina_en_blanco(visitar):
    vista, errores = visitar("?lang=constructor")
    assert errores == [] and vista["idioma"] in ("es", "en") and "juego" in vista["secciones"]


def test_si_faltan_las_historias_la_pagina_lo_dice(visitar, tmp_path):
    vista, errores = visitar("?lang=es", shutil.copytree(
        DEMO, tmp_path / "demo", ignore=shutil.ignore_patterns("historias.json")))
    assert vista["secciones"] == ["sin-historias", "porque", "corrida"] and errores


def test_las_cifras_de_la_demo_son_las_de_la_corrida_guardada(pagina):
    cuadre = EVIDENCIA["cuentas"]["cuadre"]
    perdido = {m: f"${c / 100:,.2f} {m}" for m, c in cuadre["centavos_que_se_habrian_perdido"].items()}
    textos = pagina["textos"][pagina["idioma"]]
    assert f"{cuadre['aceptados']:,}" in textos["corrida_titulo"]
    for cifra in (f" {cuadre['se_habrian_perdido_sin_acuse']}:", *perdido.values()):
        assert cifra in textos["corrida_texto"]
    html = (DEMO / "index.html").read_text(encoding="utf-8")
    assert dict(re.findall(r'<dt data-t="(\w+)"></dt><dd>([\d,]+)</dd>', html)) == {
        "aceptados": f"{cuadre['aceptados']:,}", "abonados": f"{cuadre['abonados']:,}",
        "repetidos": f"{cuadre['llegaron_mas_de_una_vez']:,}", "fallas": str(len(EVIDENCIA["fallas"])),
    }
    assert f'datetime="{EVIDENCIA["origen"]["fecha"]}"' in html
    assert cuadre["aceptados"] == cuadre["abonados"] and cuadre["cuadra"]
