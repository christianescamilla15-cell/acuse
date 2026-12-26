"""Las transacciones del servicio, una por una, sobre SQLite. La concurrencia real está en test_servicio_postgres.py."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from acuse.modelo import EstadoEntrega
from acuse.persistencia import EntregaORM, EventoORM
from acuse.ruteo import SinRutaAplicable
from acuse.servicio import libro
from acuse.servicio.mensajes import Acuse, Desenlace, RespuestaAcuse
from acuse.servicio.tablas import SalidaORM

from apoyo import nueva_bd
from apoyo_servicio import PLAZO_S, RUTAS, Reloj, aceptar, asentar, mandar, pedido, tomar


@pytest.fixture
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture
def fabrica():
    return nueva_bd()


def acusar(fabrica, reloj, entrega, huella=None, receptor="banco-norte"):
    with fabrica() as ses:
        return libro.acusar(ses, receptor, [Acuse(entrega, huella or pedido().huella)], reloj())[0]


def ver(fabrica, entrega):
    with fabrica() as ses:
        return libro.consultar(ses, entrega)


def tipos(fabrica, entrega) -> list[str]:
    return [e.tipo for e in ver(fabrica, entrega)[2]]


# ------------------------------------------------------------------------------------------------------- aceptar


def test_aceptar_guarda_la_entrega_y_su_pendiente_juntas(fabrica, reloj):
    entrega, salida, eventos = ver(fabrica, aceptar(fabrica, reloj))
    assert (entrega.estado, entrega.canal, entrega.entregado) == (EstadoEntrega.PENDIENTE, "banco-norte", False)
    assert (salida.abierta, salida.centavos, salida.huella) == (True, 152075, pedido().huella)
    assert [e.tipo for e in eventos] == ["aceptado"]


def test_si_el_pendiente_no_se_puede_guardar_tampoco_queda_la_entrega(fabrica, reloj, monkeypatch):
    def reventar(*_a, **_k):
        raise RuntimeError("se murió entre las dos escrituras")
    monkeypatch.setattr(libro, "SalidaORM", reventar)
    monkeypatch.setattr(libro, "_ya_aceptada", lambda *_: None)
    with pytest.raises(RuntimeError):
        aceptar(fabrica, reloj)
    with fabrica() as ses:
        assert ses.scalar(select(func.count()).select_from(EntregaORM)) == 0


def test_la_misma_clave_con_lo_mismo_es_la_misma_entrega(fabrica, reloj):
    with fabrica() as ses:
        primera = libro.aceptar(ses, pedido(), RUTAS, reloj())
    with fabrica() as ses:
        segunda = libro.aceptar(ses, pedido(), RUTAS, reloj())
    assert (primera.nueva, segunda.nueva, segunda.entrega_id) == (True, False, primera.entrega_id)
    assert tipos(fabrica, primera.entrega_id) == ["aceptado", "repetido"]
    with fabrica() as ses:
        assert ses.scalar(select(func.count()).select_from(SalidaORM)) == 1


@pytest.mark.parametrize("cambio", [
    {"importe": pedido().importe + 1}, {"referencia": "LIQ-9999"}, {"moneda": "USD"}, {"atributos": {"destino": "SUR"}},
])
def test_la_misma_clave_con_otro_contenido_no_pasa_ni_cambia_el_original(fabrica, reloj, cambio):
    entrega = aceptar(fabrica, reloj)
    with pytest.raises(libro.ClaveReusada):
        aceptar(fabrica, reloj, pedido(**cambio))
    assert ver(fabrica, entrega)[1].carga == pedido().carga


def test_lo_aceptado_antes_de_que_hubiera_clientes_se_puede_repetir(fabrica, reloj):
    """La versión anterior no anotaba quién pidió. Quien repita eso al actualizar no debe terminar con dos pagos."""
    entrega = aceptar(fabrica, reloj)
    assert aceptar(fabrica, reloj, pedido(cliente="tienda")) == entrega
    de_tienda = aceptar(fabrica, reloj, pedido(2, cliente="tienda"))
    assert aceptar(fabrica, reloj, pedido(2, cliente="tienda")) == de_tienda
    with pytest.raises(libro.ClaveReusada):
        aceptar(fabrica, reloj, pedido(2, cliente="nomina"))


def test_sin_ruta_no_se_guarda_nada_y_la_clave_queda_libre(fabrica, reloj):
    with pytest.raises(SinRutaAplicable):
        aceptar(fabrica, reloj, pedido(atributos={"destino": "OESTE"}))
    assert aceptar(fabrica, reloj)          # la misma clave, ya con un destino que existe


# ----------------------------------------------------------------------------------------------- tomar y asentar


def test_lo_tomado_no_lo_ve_nadie_mas_hasta_que_vence_su_arriendo(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    assert [e.entrega_id for e in tomar(fabrica, reloj, arriendo_s=30)[1]] == [entrega]
    assert tomar(fabrica, reloj)[1] == []
    reloj.avanzar(31)
    assert [e.entrega_id for e in tomar(fabrica, reloj)[1]] == [entrega]


def test_un_despachador_que_despierta_tarde_no_pisa_lo_que_hizo_el_otro(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    arriendo_viejo, _ = tomar(fabrica, reloj, arriendo_s=30)
    reloj.avanzar(31)
    arriendo_nuevo, _ = tomar(fabrica, reloj)
    assert asentar(fabrica, reloj, arriendo_nuevo, [entrega]).asentadas == 1
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA

    tarde = asentar(fabrica, reloj, arriendo_viejo, [entrega], Desenlace.FALLA)
    assert (tarde.asentadas, tarde.perdidas) == (0, 1)
    assert ver(fabrica, entrega)[0].estado is EstadoEntrega.ACUSADO


def test_cada_despachador_toma_solo_lo_de_su_canal_y_primero_lo_mas_viejo(fabrica, reloj):
    sur = aceptar(fabrica, reloj, pedido(1, atributos={"destino": "SUR"}))
    norte = [aceptar(fabrica, reloj, pedido(n)) for n in (2, 3, 4)]
    assert [e.entrega_id for e in tomar(fabrica, reloj, canal="banco-norte", lote=2)[1]] == norte[:2]
    assert [e.entrega_id for e in tomar(fabrica, reloj, canal=None)[1]] == [sur, norte[2]]


def test_que_el_receptor_conteste_que_si_no_es_una_entrega(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    fila, salida, _ = ver(fabrica, entrega)
    assert (fila.estado, fila.entregado, fila.intentos, salida.abierta) == (EstadoEntrega.ENVIADO, False, 1, True)
    assert tomar(fabrica, reloj)[1] == [], "dentro del plazo del acuse no se vuelve a mandar"


def test_una_falla_se_reintenta_cada_vez_mas_espaciada(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    for intento, espera in ((1, 2), (2, 4), (3, 8)):
        assert [e.intento for e in mandar(fabrica, reloj, Desenlace.FALLA)] == [intento]
        assert ver(fabrica, entrega)[0].estado is EstadoEntrega.FALLIDO
        reloj.avanzar(espera - 0.5)
        assert tomar(fabrica, reloj)[1] == []
        reloj.avanzar(0.6)
    mandar(fabrica, reloj)
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA


def test_lo_que_el_receptor_nunca_va_a_aceptar_espera_a_una_persona(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj, Desenlace.RECHAZO)
    reloj.avanzar(3600)
    assert tomar(fabrica, reloj)[1] == [], "repetirlo igual no lo arregla"
    with fabrica() as ses:
        [pendiente] = libro.pendientes(ses, reloj())
        assert (pendiente.abiertas, pendiente.apartadas) == (1, 1), "apartada no es resuelta: sigue contando"
        assert libro.reabrir(ses, entrega, "ana", reloj())
        assert not libro.reabrir(ses, entrega, "ana", reloj()), "ya no está apartada"
        assert not libro.reabrir(ses, "no-existe", "ana", reloj())
    assert [e.entrega_id for e in tomar(fabrica, reloj)[1]] == [entrega]
    assert [(e.tipo, e.actor) for e in ver(fabrica, entrega)[2]][-1] == ("reabierto", "ana")


def test_cerrar_una_apartada_no_la_vuelve_entregada_y_deja_escrito_quien_y_por_que(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    with fabrica() as ses:
        assert not libro.cerrar(ses, entrega, "ana", "prisa", reloj()), "todavía se está intentando"
    mandar(fabrica, reloj, Desenlace.RECHAZO)
    with fabrica() as ses:
        assert libro.cerrar(ses, entrega, "ana", "la cuenta ya no existe", reloj())
        assert not libro.cerrar(ses, entrega, "ana", "otra vez", reloj())
        assert not libro.reabrir(ses, entrega, "ana", reloj()), "cerrada es cerrada"
        assert libro.pendientes(ses, reloj()) == []
    fila, _, eventos = ver(fabrica, entrega)
    assert (fila.estado, fila.entregado) == (EstadoEntrega.FALLIDO, False)
    assert (eventos[-1].tipo, eventos[-1].actor) == ("cerrado", "ana") and "la cuenta ya no existe" in fila.detalle


def test_sin_acuse_a_tiempo_se_vuelve_a_mandar_lo_mismo_byte_por_byte(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    [primero] = mandar(fabrica, reloj)
    reloj.avanzar(PLAZO_S + 1)
    [segundo] = mandar(fabrica, reloj)
    assert (segundo.entrega_id, segundo.carga, segundo.intento) == (primero.entrega_id, primero.carga, 2)
    assert tipos(fabrica, entrega) == ["aceptado", "enviado", "sin_acuse", "enviado"]


def test_a_un_receptor_lento_se_le_espera_el_doble_en_cada_reenvio(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    plazos = []
    for _ in range(6):
        assert mandar(fabrica, reloj), "ya había vencido"
        plazos.append(ver(fabrica, entrega)[0].plazo_acuse_s)
        reloj.avanzar(plazos[-1] + 1)
    assert plazos == [10, 20, 40, 80, 80, 80]


# -------------------------------------------------------------------------------------------------------- acusar


def test_el_acuse_con_la_huella_correcta_cierra_la_entrega(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    reloj.avanzar(3)
    _, respuesta, segundos = acusar(fabrica, reloj, entrega)
    fila, salida, _ = ver(fabrica, entrega)
    assert respuesta is RespuestaAcuse.ACUSADA and 3 < segundos < 4
    assert (fila.entregado, fila.acuse_por, salida.abierta) == (True, "banco-norte", False)
    reloj.avanzar(3600)
    assert tomar(fabrica, reloj)[1] == []


def test_un_acuse_vale_aunque_al_mandar_no_se_haya_oido_la_respuesta(fabrica, reloj):
    """El banco tardó más que nuestra espera, pero lo guardó. Que él lo confirme vale más que nuestra falla."""
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj, Desenlace.FALLA)
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA
    reloj.avanzar(3600)
    assert tomar(fabrica, reloj)[1] == [], "confirmada: ya no hay nada que repetir"
    assert tipos(fabrica, entrega) == ["aceptado", "fallido", "acusado"]


@pytest.mark.parametrize("desenlace", list(Desenlace))
def test_si_confirma_mientras_se_le_manda_otra_copia_no_se_reabre_ni_cuenta_como_perdida(fabrica, reloj, desenlace):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj, Desenlace.FALLA)
    reloj.avanzar(3)
    arriendo, _ = tomar(fabrica, reloj)
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA
    asiento = asentar(fabrica, reloj, arriendo, [entrega], desenlace)
    fila, salida, _ = ver(fabrica, entrega)
    assert (asiento.asentadas, asiento.perdidas) == (1, 0)
    assert (fila.estado, fila.intentos, salida.abierta) == (EstadoEntrega.ACUSADO, 2, False)
    assert tipos(fabrica, entrega) == ["aceptado", "fallido", "acusado", "copia_de_mas"]


@pytest.mark.parametrize("cerrada", [False, True])
def test_un_acuse_cierra_lo_apartado_y_avisa_si_alguien_ya_lo_habia_cerrado(fabrica, reloj, cerrada):
    """Contestó «así no la acepto» y luego confirma que la tiene: gana lo que guardó."""
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj, Desenlace.RECHAZO)
    with fabrica() as ses:
        assert not cerrada or libro.cerrar(ses, entrega, "ana", "se paga por otro lado", reloj())
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA
    fila, salida, _ = ver(fabrica, entrega)
    assert (fila.entregado, salida.abierta) == (True, False)
    assert ("revisar que no se pagara por otro lado" in fila.detalle) is cerrada


def test_un_banco_no_puede_confirmar_lo_que_se_le_mando_a_otro(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    assert acusar(fabrica, reloj, entrega, receptor="banco-sur")[1] is RespuestaAcuse.DESCONOCIDA
    assert ver(fabrica, entrega)[0].estado is EstadoEntrega.ENVIADO
    assert [(e.tipo, e.actor) for e in ver(fabrica, entrega)[2]][-1] == ("acuse_ajeno", "banco-sur")
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA


def test_un_acuse_repetido_no_cambia_quien_ni_cuando(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    acusar(fabrica, reloj, entrega)
    antes = ver(fabrica, entrega)[0].acusado_en
    assert acusar(fabrica, reloj, entrega)[1:] == (RespuestaAcuse.YA_ACUSADA, None)
    assert ver(fabrica, entrega)[0].acusado_en == antes
    assert tipos(fabrica, entrega).count("acusado") == 1


def test_un_acuse_de_otro_contenido_no_es_una_entrega(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    otra = pedido(importe=pedido().importe + 1).huella
    assert acusar(fabrica, reloj, entrega, otra)[1] is RespuestaAcuse.HUELLA_DISTINTA
    assert ver(fabrica, entrega)[0].estado is EstadoEntrega.ENVIADO
    assert "acuse_huella_distinta" in tipos(fabrica, entrega)


def test_un_acuse_que_se_adelanta_al_asiento_se_repite_y_entra(fabrica, reloj):
    """El banco puede confirmar antes de que el despachador alcance a escribir que lo mandó."""
    entrega = aceptar(fabrica, reloj)
    arriendo, _ = tomar(fabrica, reloj)
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.AUN_NO_ENVIADA
    asentar(fabrica, reloj, arriendo, [entrega])
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA


def test_un_acuse_tardio_queda_escrito_y_lo_cierra_el_reenvio(fabrica, reloj):
    entrega = aceptar(fabrica, reloj)
    mandar(fabrica, reloj)
    reloj.avanzar(PLAZO_S + 1)
    arriendo, _ = tomar(fabrica, reloj)
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.TARDIA
    assert ver(fabrica, entrega)[0].estado is EstadoEntrega.SIN_ACUSE, "el incumplimiento ocurrió: no se borra"
    asentar(fabrica, reloj, arriendo, [entrega])
    assert acusar(fabrica, reloj, entrega)[1] is RespuestaAcuse.ACUSADA
    assert tipos(fabrica, entrega) == ["aceptado", "enviado", "sin_acuse", "acuse_tardio", "enviado", "acusado"]


def test_un_acuse_de_algo_que_nadie_mando_queda_en_la_bitacora(fabrica, reloj):
    assert acusar(fabrica, reloj, "fantasma")[1] is RespuestaAcuse.DESCONOCIDA
    with fabrica() as ses:
        evento = ses.scalars(select(EventoORM)).one()
        assert (evento.tipo, evento.entrega_id, evento.actor) == ("acuse_sin_entrega", None, "banco-norte")


# ----------------------------------------------------------------------------------------------------- pendientes


def test_lo_pendiente_envejece_aunque_nadie_haga_nada(fabrica, reloj):
    aceptar(fabrica, reloj, pedido(1))
    aceptar(fabrica, reloj, pedido(2, moneda="USD"))
    cerrada = aceptar(fabrica, reloj, pedido(3, atributos={"destino": "SUR"}))
    arriendo, _ = tomar(fabrica, reloj, canal="banco-sur")
    asentar(fabrica, reloj, arriendo, [cerrada])
    acusar(fabrica, reloj, cerrada, pedido(3).huella, "banco-sur")
    reloj.avanzar(120)
    with fabrica() as ses:
        filas = {(p.canal, p.moneda): p for p in libro.pendientes(ses, reloj())}
    assert filas.keys() == {("banco-norte", "MXN"), ("banco-norte", "USD")}, "lo confirmado ya no cuenta"
    assert all(p.mas_antigua_s > 120 and p.centavos == 152075 for p in filas.values())


def test_lo_apartado_se_cuenta_pero_no_le_presta_su_edad_a_las_demas(fabrica, reloj):
    """Una sola que nadie ha atendido haría sonar para siempre la alarma de atraso, y taparía a la siguiente."""
    aceptar(fabrica, reloj, pedido(1))
    mandar(fabrica, reloj, Desenlace.RECHAZO)
    reloj.avanzar(3600)
    with fabrica() as ses:
        [solo_apartada] = libro.pendientes(ses, reloj())
    assert (solo_apartada.abiertas, solo_apartada.apartadas, solo_apartada.mas_antigua_s) == (1, 1, 0.0)
    aceptar(fabrica, reloj, pedido(2))
    reloj.avanzar(20)
    with fabrica() as ses:
        [juntas] = libro.pendientes(ses, reloj())
    assert (juntas.abiertas, juntas.apartadas) == (2, 1) and 20 < juntas.mas_antigua_s < 21
