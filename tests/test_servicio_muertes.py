"""Matar a cualquiera de los dos, en cualquier punto, dos veces seguidas.

En cada ronda el despachador y el banco pueden morir en uno de varios puntos. Se recorren TODAS las combinaciones de dos
rondas (``historias.py``), después se deja trabajar en paz, y al final el mismo cuadre del laboratorio tiene que dar
cero hallazgos.

El mismo recorrido se repite con un emisor que se conforma con «me contestó que sí». Está para demostrar que estas
historias sí pierden pagos: si ahí también diera cero, la primera prueba no probaría nada.
"""
from __future__ import annotations

from laboratorio.cuadre import cuadrar

from apoyo_servicio import Escena, aceptar, pedido
from historias import cuentas, quedan, recorrer, ronda


def test_en_144_historias_de_muertes_no_se_pierde_ni_se_duplica_un_pago():
    informe, _ = recorrer(confiado=False)
    assert informe.hallazgos == []
    assert (informe.cifras["aceptados"], informe.cifras["abonados"]) == (144, 144)
    assert informe.cifras["llegaron_mas_de_una_vez"] == 72, "la mitad llegó repetida y se abonó una sola vez"


def test_un_emisor_que_se_conforma_con_un_202_pierde_17_en_ese_mismo_recorrido():
    """17 sale también a mano: 12 (muere el banco en la primera ronda con el envío ya asentado) + 5 (en la segunda)."""
    perdidos = [detalle for tipo, detalle in recorrer(confiado=True)[0].hallazgos if tipo == "NO_LLEGO"]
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
    salvados = recorrer(confiado=False)[0].cifras["se_habrian_perdido_sin_acuse"]
    perdidos = sum(tipo == "NO_LLEGO" for tipo, _ in recorrer(confiado=True)[0].hallazgos)
    assert salvados == perdidos == 17
