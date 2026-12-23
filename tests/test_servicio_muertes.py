"""Matar a cualquiera de los dos, en cualquier punto, dos veces seguidas.

En cada ronda el despachador y el banco pueden morir en uno de varios puntos. Se recorren TODAS las combinaciones de dos
rondas, después se deja trabajar en paz, y al final el mismo cuadre del laboratorio tiene que dar cero hallazgos.

El mismo recorrido se repite con un emisor que se conforma con «me contestó que sí». Está para demostrar que estas
historias sí pierden pagos: si ahí también diera cero, la primera prueba no probaría nada.
"""
from __future__ import annotations

import queue
from functools import cache
from itertools import product

import httpx2

from acuse.servicio import libro
from acuse.servicio.mensajes import Desenlace
from laboratorio.cuadre import Cuentas, cuadrar

from apoyo_servicio import PLAZO_S, RUTAS, Escena, aceptar, pedido

ARRIENDO_S = 30
MUERE_EL_DESPACHADOR = ("no", "tras tomar", "tras mandar")
MUERE_EL_BANCO = ("no", "con todo en el buzón", "tras guardar", "sin oír la respuesta a su acuse")
RONDAS = list(product(MUERE_EL_DESPACHADOR, MUERE_EL_BANCO))


class RespuestaPerdida:
    """La petición llega y se atiende; quien la hizo muere antes de leer la respuesta."""

    def __init__(self, cliente) -> None:
        self.cliente = cliente

    def post(self, *a, **k):
        self.cliente.post(*a, **k)
        raise httpx2.ReadTimeout("murió antes de leer la respuesta")


def ronda(escena: Escena, despachador: str = "no", banco: str = "no", *, confiado: bool = False) -> None:
    with escena.fabrica() as ses:
        arriendo, envios = libro.tomar(
            ses, canal=None, quien="d", lote=10, arriendo_s=ARRIENDO_S, momento=escena.reloj())
    if despachador != "tras tomar":
        resultados = {e.entrega_id: escena.mensajero.enviar(e) for e in envios}
        if despachador != "tras mandar" and resultados:
            with escena.fabrica() as ses:
                libro.asentar(ses, arriendo, resultados, rutas=RUTAS, retroceso=lambda _: 1.0)
                if confiado:        # «me contestó 202»: lo da por entregado y se olvida
                    for i, r in resultados.items():
                        if r.desenlace is Desenlace.DEPOSITADO:
                            libro.consultar(ses, i)[1].abierta = False
                    ses.commit()

    if banco == "con todo en el buzón":
        escena.banco.buzon = queue.Queue()
    else:
        escena.banco.guardar()
        if banco == "sin oír la respuesta a su acuse":
            escena.banco.cliente = RespuestaPerdida(escena.api)
        if banco != "tras guardar":
            escena.banco.avisar()
        escena.banco.cliente = escena.api
    escena.reloj.avanzar(max(ARRIENDO_S, PLAZO_S * 8) + 1)


def cuentas(escena: Escena, pedidos: dict) -> Cuentas:
    cliente, acuse = [], []
    with escena.fabrica() as ses:
        for entrega, p in pedidos.items():
            fila, salida, eventos = libro.consultar(ses, entrega)
            comun = {"clave": p.clave, "entrega": entrega, "referencia": p.referencia, "moneda": p.moneda}
            cliente.append({**comun, "centavos": str(p.centavos), "destino": p.atributos["destino"]})
            acuse.append({
                **comun, "centavos": str(salida.centavos), "canal": salida.canal, "estado": fila.estado.value,
                "aceptada_en": salida.aceptada_en.isoformat(),
                "acusada_en": fila.acusado_en.isoformat() if fila.acusado_en else "",
                "primer_desenlace": next((e.tipo for e in eventos if e.tipo in ("enviado", "fallido")), ""),
            })
    banco = [{
        "clave": r.clave, "referencia": r.referencia, "centavos": str(r.centavos), "moneda": r.moneda,
        "primer_intento": str(r.primer_intento), "veces": str(r.veces), "conflictos": str(r.conflictos),
    } for r in escena.abonos()]
    return Cuentas(cliente, acuse, {"banco-norte": banco})


@cache
def recorrer(*, confiado: bool):
    """Una entrega por cada historia posible de dos rondas; después, rondas sin fallas hasta que no quede nada."""
    pedidos = {}
    with Escena() as escena:
        for n, historia in enumerate(product(RONDAS, repeat=2)):
            p = pedido(n)
            pedidos[aceptar(escena.fabrica, escena.reloj, p)] = p
            for despachador, banco in historia:
                ronda(escena, despachador, banco, confiado=confiado)
            for _ in range(4):
                if not quedan(escena):
                    break
                ronda(escena, confiado=confiado)
        return cuadrar(cuentas(escena, pedidos))


def quedan(escena: Escena) -> bool:
    with escena.fabrica() as ses:
        return bool(libro.pendientes(ses, escena.reloj()))


def test_en_144_historias_de_muertes_no_se_pierde_ni_se_duplica_un_pago():
    informe = recorrer(confiado=False)
    assert informe.hallazgos == []
    assert (informe.cifras["aceptados"], informe.cifras["abonados"]) == (144, 144)
    assert informe.cifras["llegaron_mas_de_una_vez"] == 72, "la mitad llegó repetida y se abonó una sola vez"


def test_un_emisor_que_se_conforma_con_un_202_pierde_17_en_ese_mismo_recorrido():
    """17 sale también a mano: 12 (muere el banco en la primera ronda con el envío ya asentado) + 5 (en la segunda)."""
    perdidos = [detalle for tipo, detalle in recorrer(confiado=True).hallazgos if tipo == "NO_LLEGO"]
    assert len(perdidos) == 17


def test_un_banco_que_siempre_contesta_tarde_tambien_cierra_sus_pagos():
    """Guarda y confirma, pero su «recibido» nunca llega a tiempo. Si sólo se creyera lo ENVIADO, no cerrarían jamás."""
    with Escena() as escena:
        escena.el_banco_contesta_tarde = True
        pedidos = {aceptar(escena.fabrica, escena.reloj, p): p for p in map(pedido, range(5))}
        ronda(escena)
        assert not quedan(escena)
        informe = cuadrar(cuentas(escena, pedidos))
    assert (informe.hallazgos, informe.cifras["abonados"]) == ([], 5)


def test_si_una_copia_posterior_se_guarda_antes_la_primera_no_cuenta_como_perdida():
    """Con dos réplicas pasa: la que recibió el primer intento se tarda más en guardar. No se perdió nada."""
    with Escena() as escena:
        for intento in (2, 3, 1):
            escena.banco.recibir("e1", intento, {"referencia": "LIQ-1", "importe": "1520.75", "moneda": "MXN"})
            escena.banco.guardar()
        assert [(r.primer_intento, r.veces, r.conflictos) for r in escena.abonos()] == [(1, 3, 0)]


def test_lo_que_el_cuadre_dice_que_salvo_el_acuse_es_lo_que_pierde_quien_no_lo_espera():
    """El laboratorio publica «se habrían perdido N» sin correr al emisor confiado: aquí se comprueba que es cierto."""
    salvados = recorrer(confiado=False).cifras["se_habrian_perdido_sin_acuse"]
    perdidos = sum(tipo == "NO_LLEGO" for tipo, _ in recorrer(confiado=True).hallazgos)
    assert salvados == perdidos == 17
