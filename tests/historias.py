"""Las 144 historias: qué se muere, y en qué momento, en dos envíos seguidos del mismo pago.

Se recorren con dos emisores: Courier y uno que se conforma con «me contestó que sí». Las usan las pruebas de
``test_servicio_muertes.py`` y de aquí sale ``demo/historias.json``: lo que enseña la página es lo que hizo este código.
"""
from __future__ import annotations

import queue
from functools import cache
from itertools import product

import httpx2

from acuse.modelo import EstadoEntrega
from acuse.servicio import libro
from acuse.servicio.mensajes import Desenlace
from laboratorio.cuadre import Cuentas, Informe, cuadrar

from apoyo_servicio import PLAZO_S, RUTAS, Escena, aceptar, pedido

ARRIENDO_S = 30
MUERE_EL_DESPACHADOR = ("no", "tras tomar", "tras mandar")
MUERE_EL_BANCO = ("no", "con todo en el buzón", "tras guardar", "sin oír la respuesta a su acuse")
RONDAS = list(product(MUERE_EL_DESPACHADOR, MUERE_EL_BANCO))
HISTORIAS = list(product(RONDAS, repeat=2))


class Linea:
    """Por aquí avisa el banco. Si se corta, su aviso llega y se atiende, pero él muere antes de oír la respuesta."""

    def __init__(self, api, se_corta: bool) -> None:
        self.api, self.se_corta, self.respuesta = api, se_corta, ""

    def post(self, *a, **k):
        contestada = self.api.post(*a, **k)
        self.respuesta = contestada.json()[0]["respuesta"]
        if self.se_corta:
            raise httpx2.ReadTimeout("murió antes de leer la respuesta")
        return contestada


def ronda(escena: Escena, despachador: str = "no", banco: str = "no", *, confiado: bool = False) -> list[str]:
    """Una vuelta de cada uno. Devuelve lo que se vio pasar, en orden."""
    pasos: list[str] = []
    with escena.fabrica() as ses:
        arriendo, envios = libro.tomar(
            ses, canal=None, quien="d", lote=10, arriendo_s=ARRIENDO_S, momento=escena.reloj())
        if envios:
            vencida = libro.consultar(ses, envios[0].entrega_id)[0].estado is EstadoEntrega.SIN_ACUSE
            pasos.append("vence" if vencida else "toma")
    if despachador == "tras tomar":
        pasos.append("muere_tomar" if envios else "muere_ocioso")
    else:
        resultados = {e.entrega_id: escena.mensajero.enviar(e) for e in envios}
        pasos += ["manda"] * bool(resultados)
        if despachador == "tras mandar":
            pasos.append("muere_mandar" if envios else "muere_ocioso")
        elif resultados:
            with escena.fabrica() as ses:
                libro.asentar(ses, arriendo, resultados, rutas=RUTAS, retroceso=lambda _: 1.0)
                if confiado:        # «me contestó 202»: lo da por entregado y se olvida
                    for i, r in resultados.items():
                        if r.desenlace is Desenlace.DEPOSITADO:
                            libro.consultar(ses, i)[1].abierta = False
                    ses.commit()
            pasos.append("cierra" if confiado else "espera")

    if banco == "con todo en el buzón":
        pasos.append("muere_buzon" if escena.banco.buzon.qsize() else "muere_vacio")
        escena.banco.buzon = queue.Queue()
    else:
        abonados = len(escena.abonos())
        guardo = escena.banco.guardar()
        if guardo:
            pasos.append("guarda" if len(escena.abonos()) > abonados else "reconoce")
        if banco == "tras guardar":
            pasos.append("muere_guardar" if guardo else "muere_vacio")
        else:
            escena.banco.cliente = linea = Linea(escena.sin_firma, se_corta=banco != "no")
            escena.banco.avisar()
            escena.banco.cliente = escena.sin_firma
            pasos += [linea.respuesta] * bool(linea.respuesta)
            if linea.se_corta:
                pasos.append("muere_avisar" if linea.respuesta else "muere_vacio")
    escena.reloj.avanzar(max(ARRIENDO_S, PLAZO_S * 8) + 1)
    return pasos


def quedan(escena: Escena) -> bool:
    with escena.fabrica() as ses:
        return bool(libro.pendientes(ses, escena.reloj()))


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
def recorrer(*, confiado: bool) -> tuple[Informe, list[dict]]:
    """Un pago por historia, y rondas sin fallas hasta que no quede nada. Da el cuadre y lo que pasó en cada una."""
    pedidos, vistas = {}, []
    with Escena() as escena:
        for n, historia in enumerate(HISTORIAS):
            p = pedido(n)
            entrega = aceptar(escena.fabrica, escena.reloj, p)
            pedidos[entrega] = p
            rondas = [ronda(escena, despachador, banco, confiado=confiado) for despachador, banco in historia]
            while quedan(escena) and len(rondas) < 6:
                rondas.append(ronda(escena, confiado=confiado))
            veces = next((r.veces for r in escena.abonos() if r.clave == entrega), 0)
            vistas.append({"veces": veces, "rondas": rondas})
        return cuadrar(cuentas(escena, pedidos)), vistas
