"""El cuadre tiene que fallar cuando debe: aquí se le altera la verdad, una vez por cada cosa que revisa."""
from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys

import pytest

from laboratorio.carga import Bitacora, pagos, percentil, resumen
from laboratorio.cuadre import ALTERACIONES, Cuentas, control_negativo, cuadrar

from apoyo import RAIZ_REPO


def cuentas(n: int = 6) -> Cuentas:
    cliente, acuse, bancos = [], [], {"banco-norte": [], "banco-sur": []}
    for i in range(n):
        canal = "banco-norte" if i % 2 else "banco-sur"
        comun = {"referencia": f"LIQ-{i}", "centavos": str(1000 + i), "moneda": "MXN"}
        cliente.append({**comun, "clave": f"clave-{i}", "entrega": f"e{i}", "destino": "NORTE" if i % 2 else "SUR"})
        acuse.append({**comun, "clave": f"clave-{i}", "entrega": f"e{i}", "canal": canal, "estado": "ACUSADO",
                      "aceptada_en": "2026-12-23 10:00:00+00", "acusada_en": f"2026-12-23 10:00:{i * 10:02d}+00",
                      "primer_desenlace": "enviado"})
        bancos[canal].append({**comun, "clave": f"e{i}", "primer_intento": "1", "veces": "1", "conflictos": "0"})
    return Cuentas(cliente, acuse, bancos)


def test_tres_cuentas_iguales_cuadran_y_dan_sus_cifras():
    informe = cuadrar(cuentas())
    assert informe.cuadra and informe.cifras["aceptados"] == 6
    assert informe.cifras["centavos_por_banco_y_moneda"] == {"banco-norte MXN": 3009, "banco-sur MXN": 3006}
    assert (informe.cifras["confirmadas_a_tiempo"], informe.cifras["demora_s"]["maxima"]) == (4, 50.0)


@pytest.mark.parametrize("alteracion", ALTERACIONES)
def test_cada_alteracion_sale_a_la_luz_por_su_motivo(alteracion):
    assert control_negativo(cuentas())[alteracion]


def test_el_control_negativo_cubre_cada_motivo_del_cuadre():
    """Una revisión nueva sin su alteración sería una que nadie ha visto fallar."""
    motivos = set(re.findall(r'anotar\(\s*"([A-Z_]+)"', inspect.getsource(cuadrar)))
    assert motivos - {motivo for motivo, _ in ALTERACIONES.values()} == {"SUMAS"}, "la de sumas repite a las demás"


def test_solo_el_cliente_sabe_a_que_banco_iba():
    """Si Acuse se equivoca de banco, él y el banco están de acuerdo: lo delata la cuenta del cliente."""
    c = cuentas()
    for fila in (c.acuse[0], c.acuse[1]):
        fila["canal"] = {"banco-norte": "banco-sur", "banco-sur": "banco-norte"}[fila["canal"]]
    c.bancos["banco-norte"][0], c.bancos["banco-sur"][0] = c.bancos["banco-sur"][0], c.bancos["banco-norte"][0]
    assert [t for t, _ in cuadrar(c).hallazgos] == ["BANCO_EQUIVOCADO"] * 2


def test_lo_que_se_pidio_sin_respuesta_puede_estar_o_no_pero_si_esta_tuvo_que_llegar():
    c = cuentas()
    c.cliente[0]["entrega"] = ""                      # el cliente nunca supo; Acuse sí lo tiene y llegó
    assert cuadrar(c).cuadra
    c.bancos["banco-sur"].pop(0)
    assert {t for t, _ in cuadrar(c).hallazgos} == {"NO_LLEGO", "SUMAS"}


def test_cuenta_lo_que_salvo_el_acuse_y_lo_que_salvo_la_clave():
    c = cuentas()
    c.bancos["banco-norte"][0].update(primer_intento="2")       # su primer 202 nunca quedó guardado
    c.bancos["banco-sur"][0].update(veces="3")                  # llegó tres veces; se abonó una
    informe = cuadrar(c)
    assert informe.cuadra
    assert (informe.cifras["se_habrian_perdido_sin_acuse"], informe.cifras["llegaron_mas_de_una_vez"]) == (1, 1)


def test_en_la_consola_falla_con_codigo_de_salida(tmp_path):
    import csv
    c = cuentas()
    for nombre, filas in {"cliente": c.cliente, "acuse": c.acuse, **c.bancos}.items():
        with (tmp_path / f"{nombre}.csv").open("w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, filas[0])
            escritor.writeheader()
            escritor.writerows(filas)

    def correr() -> int:
        return subprocess.run([sys.executable, "-m", "laboratorio.cuadre", str(tmp_path), "--control-negativo"],
                              cwd=RAIZ_REPO, capture_output=True, check=False).returncode
    assert correr() == 0
    assert all(json.loads((tmp_path / "cuadre.json").read_text(encoding="utf-8"))["control_negativo"].values())
    texto = (tmp_path / "banco-sur.csv").read_text(encoding="utf-8")
    (tmp_path / "banco-sur.csv").write_text(texto.replace(",1000,", ",1001,"), encoding="utf-8")
    assert correr() == 1


def test_la_carga_es_la_misma_para_la_misma_semilla():
    assert pagos(50, 7) == pagos(50, 7) != pagos(50, 8)
    assert len({p.clave for p in pagos(500, 7)}) == 500
    assert all(p.centavos > 0 for p in pagos(500, 7))


def test_el_resumen_de_la_carga_no_esconde_los_errores():
    b = Bitacora(intentos=[(0.1, 5, "202"), (0.2, 5, "503"), (1.5, 4000, "ReadTimeout"), (1.9, 6, "200")],
                 aceptados=[{"entrega": "a", "intentos": 2}, {"entrega": "", "intentos": 9}], demoras_ms=[5, 7, 4100])
    r = resumen(b, 40, 2)
    assert (r["aceptados"], r["sin_respuesta"], r["repetidos_por_el_cliente"]) == (1, 1, 2)
    assert r["mal_por_segundo"] == [(0, 1), (1, 1)]
    assert percentil([5, 7, 4100], 0.99) == 4100 and percentil([], 0.5) == 0
