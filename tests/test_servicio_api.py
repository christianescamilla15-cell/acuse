"""La API del servicio: qué se acepta, qué se contesta cuando algo falla y quién puede acusar."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DataError, IntegrityError, InternalError, OperationalError, ProgrammingError
from sqlalchemy.exc import TimeoutError as PoolAgotado

from acuse.cifras import hash_fila, normalizar_importe
from acuse.servicio.api import crear_app
from acuse.servicio.firma import TOLERANCIA_S, FirmaInvalida, de_peticion, firmar, verificar
from acuse.servicio.mensajes import Desenlace, RespuestaAcuse
from laboratorio.banco import huella

from apoyo_servicio import CLIENTES, LLAVE, LLAVES, Escena, ajustes, mandar, pedido

TRABAJO = {"referencia": "LIQ-0001", "importe": "1520.75", "moneda": "MXN", "atributos": {"destino": "NORTE"}}


@pytest.fixture
def escena():
    with Escena() as escena:
        yield escena


def pedir(escena, cuerpo=None, clave="clave-0001", como=None):
    api = escena.como(como) if como else escena.api
    return api.post("/v1/trabajos", json={**TRABAJO, **(cuerpo or {})}, headers={"Idempotency-Key": clave})


def acusar(escena, entrega, *, receptor="banco-norte", llave=LLAVE, suma=pedido().huella, atraso_s=0.0):
    cuerpo = json.dumps({"receptor": receptor, "acuses": [{"entrega": entrega, "huella": suma}]}).encode()
    firma = firmar(llave, cuerpo, escena.reloj().timestamp() - atraso_s)
    return escena.sin_firma.post("/v1/acuses", content=cuerpo,
                                 headers={"Acuse-Firma": firma, "Content-Type": "application/json"})


def test_aceptar_es_202_y_repetir_es_200_con_la_misma_entrega(escena):
    primera, segunda = pedir(escena), pedir(escena)
    assert (primera.status_code, segunda.status_code) == (202, 200)
    assert primera.json()["entrega"] == segunda.json()["entrega"]
    assert (primera.json()["nueva"], segunda.json()["nueva"]) == (True, False)


@pytest.mark.parametrize("cuerpo, error", [
    ({"importe": "1520.76"}, "clave_reusada"),
    ({"atributos": {"destino": "OESTE"}, "referencia": "LIQ-2"}, "clave_reusada"),
])
def test_reusar_una_clave_se_explica(escena, cuerpo, error):
    pedir(escena)
    r = pedir(escena, cuerpo)
    assert (r.status_code, r.json()["error"]) == (422, error)


def test_un_destino_que_no_existe_se_dice_en_la_cara(escena):
    r = pedir(escena, {"atributos": {"destino": "OESTE"}})
    assert (r.status_code, r.json()["error"]) == (422, "sin_ruta") and "OESTE" in r.json()["detalle"]


@pytest.mark.parametrize("cambio", [
    {"importe": 1520.75}, {"importe": "1520.7"}, {"importe": "1520.755"}, {"importe": "1,520.75"}, {"importe": "0.00"},
    {"importe": "-1.00"}, {"moneda": "mxn"}, {"referencia": "  "}, {"referencia": " LIQ-1"}, {"de_mas": 1},
])
def test_el_servicio_no_redondea_ni_recorta_ni_adivina(escena, cambio):
    r = pedir(escena, cambio)
    assert (r.status_code, r.json()["error"]) == (422, "peticion_invalida")


@pytest.mark.parametrize("texto", ["LIQ\x00-1", "\x00", "LIQ\n1", "LIQ-1\x7f", "\ud800"])
def test_lo_que_la_base_no_puede_guardar_se_rechaza_al_entrar(escena, texto):
    """Un NUL no cabe en PostgreSQL. Aceptarlo aquí sería contestar «repítelo» a algo que nunca va a pasar."""
    for cambio in ({"referencia": texto}, {"atributos": {"destino": texto}}, {"atributos": {texto: "NORTE"}}):
        # Con los acentos escapados viaja hasta un carácter partido a la mitad, que en UTF-8 no existe.
        cuerpo = json.dumps({**TRABAJO, **cambio}).encode()
        r = escena.api.post("/v1/trabajos", content=cuerpo, headers={
            "Idempotency-Key": "clave-0001", "Content-Type": "application/json"})
        assert (r.status_code, r.json()["error"]) == (422, "peticion_invalida")


def test_todo_error_tiene_la_misma_forma(escena):
    ilegible = escena.api.post("/v1/trabajos", content=b"\x80", headers={"Idempotency-Key": "clave-0001",
                                                                             "Content-Type": "application/json"})
    casos = {ilegible: 400, escena.api.get("/v1/nada"): 404, escena.api.get("/v1/trabajos"): 405}
    for respuesta, codigo in casos.items():
        assert respuesta.status_code == codigo and set(respuesta.json()) == {"error", "detalle"}


@pytest.mark.parametrize("clave", ["", "corta", "con espacios no", "x" * 65])
def test_sin_una_clave_util_no_se_acepta_nada(escena, clave):
    assert pedir(escena, clave=clave).status_code == 422


@pytest.mark.parametrize("error", [
    OperationalError("x", {}, ConnectionError("se fue la primaria")),
    InternalError("x", {}, RuntimeError("cannot execute INSERT in a read-only transaction")),
    PoolAgotado("sin conexiones libres"),
])
def test_sin_base_se_contesta_503_y_que_se_repita_con_la_misma_clave(escena, monkeypatch, error):
    def fallar(*_a, **_k):
        raise error
    monkeypatch.setattr("acuse.servicio.libro.aceptar", fallar)
    r = pedir(escena)
    assert (r.status_code, r.json()["error"], r.headers["retry-after"]) == (503, "base_no_disponible", "1")


@pytest.mark.parametrize("defecto", [ProgrammingError, IntegrityError, DataError])
def test_un_defecto_no_se_disfraza_de_caida(escena, monkeypatch, defecto):
    def fallar(*_a, **_k):
        raise defecto("select nada", {}, RuntimeError("esto no se arregla esperando"))
    monkeypatch.setattr("acuse.servicio.libro.aceptar", fallar)
    with pytest.raises(defecto):
        pedir(escena)


# -------------------------------------------------------------------------------------------------------- acuses


def test_solo_quien_tiene_la_llave_puede_acusar(escena):
    entrega = pedir(escena).json()["entrega"]
    assert acusar(escena, entrega, llave=b"una-llave-que-nadie-dio-de-32-bytes").status_code == 401
    assert acusar(escena, entrega, atraso_s=TOLERANCIA_S + 5).status_code == 401, "una petición vieja no se repite"
    lote = {"receptor": "x", "acuses": [{"entrega": entrega, "huella": "0" * 64}]}
    sin_firma = escena.sin_firma.post("/v1/acuses", json=lote)
    assert (sin_firma.status_code, sin_firma.json()["error"]) == (401, "firma_invalida")
    assert acusar(escena, entrega).json() == [{"entrega": entrega, "respuesta": RespuestaAcuse.AUN_NO_ENVIADA.value}]


def test_un_banco_no_puede_hacerse_pasar_por_otro_ni_confirmar_lo_ajeno(escena):
    entrega = pedir(escena).json()["entrega"]                            # va para banco-norte
    mandar(escena.fabrica, escena.reloj)
    del_sur = {"llave": LLAVES["banco-sur"][0]}
    assert acusar(escena, entrega, receptor="banco-norte", **del_sur).status_code == 401, "dice ser quien no es"
    assert acusar(escena, entrega, receptor="banco-este", **del_sur).status_code == 401, "nadie lo conoce"
    ajeno = acusar(escena, entrega, receptor="banco-sur", **del_sur)
    assert ajeno.json() == [{"entrega": entrega, "respuesta": RespuestaAcuse.DESCONOCIDA.value}]
    assert escena.api.get(f"/v1/entregas/{entrega}").json()["entregado"] is False
    assert acusar(escena, entrega).json() == [{"entrega": entrega, "respuesta": RespuestaAcuse.ACUSADA.value}]


def test_la_firma_cubre_el_cuerpo_y_la_hora():
    firma = firmar(LLAVE, b"cuerpo", 1000)
    verificar([LLAVE], b"cuerpo", firma, 1000 + TOLERANCIA_S)
    verificar([b"la-nueva", LLAVE], b"cuerpo", firma, 1000)
    for cuerpo, encabezado, momento, llaves in (
        (b"cuerpo!", firma, 1000, [LLAVE]), (b"cuerpo", firma.replace("t=1000", "t=1001"), 1000, [LLAVE]),
        (b"cuerpo", firma, 1000 + TOLERANCIA_S + 1, [LLAVE]), (b"cuerpo", None, 1000, [LLAVE]),
        (b"cuerpo", "v1=x", 1000, [LLAVE]), (b"cuerpo", firma, 1000, []),
    ):
        with pytest.raises(FirmaInvalida):
            verificar(llaves, cuerpo, encabezado, momento)


@pytest.mark.parametrize("referencia, importe, moneda", [
    ("LIQ-1", "0.01", "MXN"), ("Ñandú «7»", "1520.75", "USD"),
    ("a/b\\c\"d", "9999999999999.99", "MXN"), ("x", "10.00", "EUR"),
])
def test_acuse_y_banco_calculan_la_misma_huella_por_separado(referencia, importe, moneda):
    centavos = int(importe.replace(".", ""))
    assert huella(referencia, centavos, moneda) == hash_fila(referencia, normalizar_importe(importe), moneda)


# ------------------------------------------------------------------------------------------------- quién es el cliente


def test_nadie_pide_ni_consulta_ni_opera_sin_firmar(escena):
    entrega = pedir(escena).json()["entrega"]
    una = f"/v1/entregas/{entrega}"
    for metodo, ruta, cuerpo in (
        ("POST", "/v1/trabajos", TRABAJO), ("GET", una, None), ("POST", f"{una}/reintento", {"actor": "ana"}),
        ("POST", f"{una}/cierre", {"actor": "ana", "motivo": "prisa"}),
    ):
        r = escena.sin_firma.request(metodo, ruta, json=cuerpo, headers={"Idempotency-Key": "clave-0002"})
        assert (r.status_code, r.json()["error"]) == (401, "no_identificado"), ruta
    with escena.fabrica() as ses:
        assert ses.connection().exec_driver_sql("SELECT count(*) FROM entregas").scalar() == 1


@pytest.mark.parametrize("cambio", [
    {"metodo": "PUT"}, {"ruta": "/v1/trabajos/"}, {"clave": "clave-0002"}, {"cuerpo": b"{}"}, {"quien": "nomina"},
    {"quien": "nadie"}, {"atraso_s": TOLERANCIA_S + 5}, {},
])
def test_la_firma_del_cliente_cubre_todo_lo_que_decide_un_pago(escena, cambio):
    """Se firma una cosa y se manda otra. Sin la clave adentro, quien viera pasar un pago podría pedirlo dos veces."""
    cuerpo = json.dumps(TRABAJO).encode()
    firmado = {"metodo": "POST", "ruta": "/v1/trabajos", "clave": "clave-0001", "cuerpo": cuerpo}
    firmado |= {k: v for k, v in cambio.items() if k in firmado}
    momento = escena.reloj().timestamp() - cambio.get("atraso_s", 0)
    r = escena.sin_firma.post("/v1/trabajos", content=cuerpo, headers={
        "Content-Type": "application/json", "Idempotency-Key": "clave-0001",
        "Acuse-Cliente": cambio.get("quien", "tienda"),
        "Acuse-Firma": firmar(CLIENTES["tienda"][0], de_peticion(**firmado), momento)})
    assert r.status_code == (401 if cambio else 202), r.text


def test_cada_cliente_ve_solo_lo_suyo_y_operacion_ve_todo(escena):
    entrega = pedir(escena).json()["entrega"]
    una = f"/v1/entregas/{entrega}"
    vista = escena.api.get(una).json()
    assert vista["cliente"] == vista["historia"][0]["actor"] == "tienda"
    ajena, inexistente = escena.como("nomina").get(una), escena.como("nomina").get(f"/v1/entregas/{'0' * 32}")
    assert (ajena.status_code, ajena.json()["error"]) == (inexistente.status_code, inexistente.json()["error"])
    assert ajena.status_code == 404, "ni siquiera se le dice que existe"
    assert escena.como("operacion").get(una).status_code == 200


def test_la_clave_de_otro_cliente_no_devuelve_ni_cuenta_su_pago(escena):
    entrega = pedir(escena).json()["entrega"]
    r = escena.como("nomina").post("/v1/trabajos", json=TRABAJO, headers={"Idempotency-Key": "clave-0001"})
    assert (r.status_code, r.json()["error"]) == (422, "clave_reusada")
    assert entrega not in r.text and TRABAJO["referencia"] not in r.text


def test_pedir_pagos_y_operarlos_son_dos_llaves_distintas(escena):
    entrega = pedir(escena).json()["entrega"]
    mandar(escena.fabrica, escena.reloj, Desenlace.RECHAZO)
    negadas = [
        pedir(escena, clave="clave-0002", como="operacion"),
        escena.api.post(f"/v1/entregas/{entrega}/reintento", json={"actor": "ana"}),
        escena.api.post(f"/v1/entregas/{entrega}/cierre", json={"actor": "ana", "motivo": "prisa"}),
    ]
    assert [(r.status_code, r.json()["error"]) for r in negadas] == [(403, "no_le_toca")] * 3
    assert escena.api.get(f"/v1/entregas/{entrega}").json()["apartada"] is True, "nadie la movió"


# ----------------------------------------------------------------------------------------------- consultar y operar


def test_una_entrega_se_explica_sola(escena):
    entrega = pedir(escena).json()["entrega"]
    r = escena.api.get(f"/v1/entregas/{entrega}").json()
    assert (r["importe"], r["estado"], r["entregado"], r["apartada"]) == ("1520.75", "PENDIENTE", False, False)
    assert [e["tipo"] for e in r["historia"]] == ["aceptado"]
    assert escena.api.get(f"/v1/entregas/{'0' * 32}").status_code == 404
    assert escena.api.get("/v1/entregas/no%00es%20un%20id").status_code == 422
    for decision in ("reintento", "cierre"):
        r = escena.como("operacion").post(f"/v1/entregas/{entrega}/{decision}", json={"actor": "ana"} | (
            {"motivo": "prisa"} if decision == "cierre" else {}))
        assert (r.status_code, r.json()["error"]) == (409, "no_apartada"), "todavía se está intentando"


def test_lo_apartado_lo_reabre_o_lo_cierra_una_persona_y_queda_escrito(escena):
    entrega = pedir(escena).json()["entrega"]
    ver, reabrir, cerrar = (f"/v1/entregas/{entrega}{x}" for x in ("", "/reintento", "/cierre"))
    mandar(escena.fabrica, escena.reloj, Desenlace.RECHAZO)
    assert escena.api.get(ver).json()["apartada"] is True
    operacion = escena.como("operacion")
    assert operacion.post(reabrir, json={"actor": "ana"}).status_code == 202
    mandar(escena.fabrica, escena.reloj, Desenlace.RECHAZO)
    assert operacion.post(cerrar, json={"actor": "ana"}).status_code == 422, "sin motivo no se cierra"
    assert operacion.post(cerrar, json={"actor": "ana", "motivo": "la cuenta ya no existe"}).status_code == 200
    r = escena.api.get(ver).json()
    assert (r["estado"], r["entregado"], r["apartada"]) == ("FALLIDO", False, False)
    assert [(e["tipo"], e["actor"]) for e in r["historia"]][-1] == ("cerrado", "ana")
    assert 'acuse_pendientes{canal="banco-norte"} 0.0' in escena.api.get("/metrics").text


def test_el_pod_no_recibe_trafico_hasta_que_la_base_tiene_su_esquema(escena):
    sin_base = OperationalError("x", {}, ConnectionError())
    respuestas = iter([sin_base, False, True, AssertionError("no se vuelve a preguntar")])

    def al_dia() -> bool:
        r = next(respuestas)
        if isinstance(r, Exception):
            raise r
        return r
    api = TestClient(crear_app(escena.fabrica, ajustes(), esquema_al_dia=al_dia))
    # Tras el primer «sí», una caída de la base ya no saca a todas las réplicas a la vez.
    assert [api.get("/lista").status_code for _ in range(4)] == [503, 503, 200, 200]
    assert api.get("/salud").status_code == 200


def test_las_medidas_distinguen_que_no_hay_de_que_no_se_sabe(escena):
    entrega = pedir(escena).json()["entrega"]
    escena.api.get(f"/v1/entregas/{entrega}")
    escena.reloj.avanzar(90)
    texto = escena.api.get("/metrics").text
    assert 'acuse_pendientes{canal="banco-norte"} 1.0' in texto
    assert 'acuse_pendientes{canal="banco-sur"} 0.0' in texto, "un canal sin pendientes se publica en cero"
    assert 'acuse_pendientes_centavos{canal="banco-norte",moneda="MXN"} 152075.0' in texto
    norte = 'acuse_pendiente_mas_antigua_segundos{canal="banco-norte"}'
    edad = next(x for x in texto.splitlines() if x.startswith(norte))
    assert float(edad.split()[-1]) > 90
    assert 'ruta="/v1/entregas/{entrega}"' in texto and entrega not in texto, "una serie por ruta, no por entrega"

    with escena.fabrica() as ses:
        ses.connection().exec_driver_sql("DROP TABLE salidas")
    texto = escena.api.get("/metrics").text
    assert "acuse_libro_legible 0.0" in texto and "acuse_pendientes{" not in texto


def test_los_contadores_que_vigila_una_alarma_existen_en_cero_desde_el_arranque(escena):
    texto = escena.api.get("/metrics").text       # nadie ha pedido nada todavía
    for serie in (
        'acuse_acuses_total{respuesta="huella_distinta"}',
        'acuse_aceptados_total{canal="banco-sur"}',
        'acuse_confirmacion_segundos_bucket{canal="banco-sur",le="30.0"}',
        'acuse_http_segundos_count{codigo="503",metodo="POST",ruta="/v1/trabajos"}',
    ):
        assert f"{serie} 0.0" in texto, "si nace con el primer caso, nace en 1 y para Prometheus nunca subió"
