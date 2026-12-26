"""Lo que decide si una corrida del laboratorio sale en verde. Lo demás necesita un clúster: corre en plataforma.yml."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from laboratorio import caos
from laboratorio.caos import Falla, Laboratorio, NoCumplio, esperar, problemas, resumen

BUENA = {
    "origen": {"fecha": "2026-12-23", "corrida": ""}, "configuracion": {"por_segundo": 40.0, "segundos": 720},
    "cuentas": {
        "cuadra": True, "carga_sin_contradicciones": True, "bandeja_vacia_en_s": 0.4,
        "carga": {"intentos": 1000, "respuestas": {"202": 990, "ConnectError": 10}, "demora_ms": {"p50": 8.0}},
        "cuadre": {
            "aceptados": 990, "abonados": 990, "a_tiempo_s": 30, "llegaron_mas_de_una_vez": 7, "demora_s": {"p50": 0.9},
            "centavos_por_banco_y_moneda": {"banco-norte MXN": 152075}, "se_habrian_perdido_sin_acuse": 3,
            "centavos_que_se_habrian_perdido": {"MXN": 4500}, "control_negativo": {"un centavo de más": True},
        },
    },
    "terraform": {"sin_diferencias": True, "alguna_llave_esta": False, "el_nombre_del_secreto_esta": True,
                  "cada_banco_tiene_solo_la_suya": True},
    "helm": {"sin_diferencias": True, "un_cambio_a_mano_se_nota": True, "terraform_lo_nota": False},
    "objetivos": {"aceptar": {"logrado": 0.99}, "confirmar": {"logrado": 0.985}},
    "fallas": [{
        "nombre": "Muere algo", "se_esperaba": "que vuelva", "segundo": 20.0, "cumplio": True, "con_carga": True,
        "motivo": "", "medido": {"completa_en_s": 9.1}, "peticiones_mal": 10, "sin_aceptar_s": 0.1,
        "tope_sin_aceptar_s": 2}],
}


def test_una_corrida_buena_no_tiene_problemas_y_su_resumen_da_las_cifras():
    assert problemas(BUENA) == []
    texto = resumen(BUENA)
    for dato in ("40 pagos por segundo durante 12 minutos", "**Cuadra**", "$1,520.75", "**3** (MXN $45.00)",
                 "99.000% (meta 99.5 %)", "| 20 | Muere algo |", "se notó",
                 "se nota con `kubectl diff` y no con `terraform plan`"):
        assert dato in texto


@pytest.mark.parametrize("donde, valor, dice", [
    (("cuentas", "cuadra"), False, "no cuadran"),
    (("cuentas", "carga_sin_contradicciones"), False, "se contradijo"),
    (("terraform", "sin_diferencias"), False, "diferencias"),
    (("terraform", "alguna_llave_esta"), True, "una llave quedó"),
    (("terraform", "cada_banco_tiene_solo_la_suya"), False, "no es la suya"),
    (("terraform", "el_nombre_del_secreto_esta"), False, "ni el nombre"),
    (("helm", "sin_diferencias"), False, "no es lo que pidió el chart"),
    (("helm", "un_cambio_a_mano_se_nota"), False, "no nota un cambio"),
    (("fallas", 0, "cumplio"), False, "Muere algo"),
    (("fallas", 0, "con_carga"), False, "ya no había carga"),
    (("fallas", 0, "sin_aceptar_s"), 2.1, "2.1 s sin aceptar un pago, y el tope son 2"),
])
def test_cualquier_cosa_mal_pone_la_corrida_en_rojo(donde, valor, dice):
    evidencia = copy.deepcopy(BUENA)
    *camino, ultimo = donde
    lugar = evidencia
    for paso in camino:
        lugar = lugar[paso]
    lugar[ultimo] = valor
    assert [p for p in problemas(evidencia) if dice in p] and len(problemas(evidencia)) == 1


def test_una_llave_donde_no_debe_estar_se_encuentra(tmp_path, monkeypatch):
    lab = Laboratorio(str(tmp_path), tmp_path, 1, 10)
    llaves = {"banco-norte": "llave-del-norte", "banco-sur": "llave-del-sur"}
    monkeypatch.setenv("TF_VAR_llaves_acuses", json.dumps(llaves))
    monkeypatch.setenv("TF_VAR_llaves_clientes", json.dumps({"tienda": "llave-de-la-tienda"}))
    monkeypatch.setattr(lab, "terraform", lambda *_, codigos: (0, ""))
    repartidas = {banco: {"llave": llave} for banco, llave in llaves.items()}
    monkeypatch.setattr(caos, "secreto", lambda _, banco: repartidas[banco])
    estado = tmp_path / "terraform.tfstate"

    estado.write_text('{"name": "llaves-acuses"}')
    visto = lab.revisar_terraform()
    assert (visto["alguna_llave_esta"], visto["cada_banco_tiene_solo_la_suya"]) == (False, True)

    estado.write_text('{"name": "llaves-acuses", "data": "llave-del-sur"}')
    repartidas["banco-norte"]["otra"] = "llave-del-sur"
    visto = lab.revisar_terraform()
    assert (visto["alguna_llave_esta"], visto["cada_banco_tiene_solo_la_suya"]) == (True, False)

    estado.write_text('{"name": "llaves-acuses", "data": "llave-de-la-tienda"}')
    assert lab.revisar_terraform()["alguna_llave_esta"], "las de los clientes tampoco se guardan"


def test_una_falla_que_no_sale_como_se_esperaba_se_anota_y_se_repara_antes_de_seguir(tmp_path, monkeypatch):
    lab = Laboratorio("pila", tmp_path, 1, 10)
    reparaciones = []
    monkeypatch.setattr(lab, "aplicar", lambda *_, codigos: reparaciones.append(codigos))

    def no_paso() -> dict:
        raise NoCumplio("nunca sonó")
    lab.provocar("borrar una regla", "suena", no_paso, calma_s=0)
    assert [(f.cumplio, f.con_carga, f.motivo) for f in lab.fallas] == [(False, False, "NoCumplio: nunca sonó")]
    assert reparaciones == [(0, 1)]


def test_a_cada_falla_se_le_cuenta_lo_que_vio_el_cliente_mientras_duro():
    lab = Laboratorio("pila", Path("."), 1, 100)
    lab.fallas = [Falla("a", "", 10.0, 2, duro_s=3), Falla("b", "", 50.0, 2, duro_s=2)]
    # El último de antes entró en el 9.9 y el siguiente hasta el 14.4: ese rato es de la primera falla, aunque termine
    # después de ella.
    aceptados = [9.8, 9.9, 14.4, 14.5, *(50 + n / 10 for n in range(30))]
    lab._lo_que_vio_el_cliente([[9, 5], [10, 1], [11, 7], [12, 3], [99, 9]], aceptados)
    assert [(f.peticiones_mal, f.sin_aceptar_s) for f in lab.fallas] == [(11, 4.5), (0, 0.1)]


def test_esperar_se_rinde_y_dice_por_que(monkeypatch):
    monkeypatch.setattr(caos.time, "sleep", lambda _: None)
    respuestas = iter([OSError("sin red"), False, True])

    def preguntar():
        r = next(respuestas)
        if isinstance(r, Exception):
            raise r
        return r
    assert esperar("algo", preguntar, 5) >= 0, "un tropiezo al preguntar es «todavía no»"

    def sin_red():
        raise OSError("sin red")
    with pytest.raises(NoCumplio, match="no pasó: algo.*sin red"):
        esperar("algo", sin_red, 0.05)
