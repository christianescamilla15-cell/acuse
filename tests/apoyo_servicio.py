"""Apoyo de las pruebas del servicio: un reloj que se mueve a mano, dos canales y un banco conectado de verdad.

El banco es el mismo del laboratorio (``laboratorio.banco``) y habla con la API real del servicio, con su firma. Lo
único simulado es la red entre los dos.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from decimal import Decimal

import httpx2
from fastapi.testclient import TestClient

from acuse.modelo import ahora
from acuse.persistencia import crear_engine
from acuse.servicio import libro
from acuse.servicio.ajustes import Ajustes, Rutas
from acuse.servicio.api import crear_app
from acuse.servicio.envio import Mensajero
from acuse.servicio.mensajes import Desenlace, Pedido, Resultado
from laboratorio import banco as laboratorio_banco
from laboratorio.cliente import Firmante

from apoyo import nueva_bd

LLAVE = b"llave-de-prueba-con-mas-de-32-bytes!!"
LLAVES = {"banco-norte": (LLAVE,), "banco-sur": (b"otra-llave-de-prueba-con-mas-de-32-bytes",)}
CLIENTES = {
    "tienda": (b"la-llave-de-la-tienda-de-mas-de-32-bytes",), "nomina": (b"la-llave-de-la-nomina-de-mas-de-32-bytes",),
    "operacion": (b"la-llave-de-operacion-de-mas-de-32-bytes",),
}
PLAZO_S = 10
RUTAS = Rutas.desde_json(json.dumps({
    "canales": {
        "banco-norte": {"url": "http://banco-norte/v1/liquidaciones", "plazo_acuse_s": PLAZO_S},
        "banco-sur": {"url": "http://banco-sur/v1/liquidaciones", "plazo_acuse_s": PLAZO_S},
    },
    "reglas": [
        {"nombre": "al-norte", "canal": "banco-norte", "cuando": {"destino": "NORTE"}, "prioridad": 10},
        {"nombre": "al-sur", "canal": "banco-sur", "cuando": {"destino": "SUR"}, "prioridad": 20},
    ],
}))


class Reloj:
    """Avanza un milisegundo cada vez que se le pregunta: dos hechos nunca ocurren «al mismo tiempo»."""

    def __init__(self) -> None:
        self.momento = ahora()

    def __call__(self) -> datetime:
        self.momento += timedelta(milliseconds=1)
        return self.momento

    def avanzar(self, segundos: float) -> None:
        self.momento += timedelta(seconds=segundos)


def ajustes(**cambios) -> Ajustes:
    return Ajustes(**{
        "bd": "sqlite://", "rutas": RUTAS, "llaves_acuses": LLAVES, "llaves_clientes": CLIENTES, "quien": "prueba",
        **cambios})


def pedido(n: int = 1, **cambios) -> Pedido:
    return Pedido(**{
        "clave": f"clave-{n:04d}", "referencia": f"LIQ-{n:04d}", "importe": Decimal("1520.75"), "moneda": "MXN",
        "atributos": {"destino": "NORTE"}, **cambios})


def aceptar(fabrica, reloj, trabajo: Pedido | None = None) -> str:
    with fabrica() as ses:
        return libro.aceptar(ses, trabajo or pedido(), RUTAS, reloj()).entrega_id


def tomar(fabrica, reloj, *, canal="banco-norte", lote=10, arriendo_s=30):
    with fabrica() as ses:
        return libro.tomar(ses, canal=canal, quien="a", lote=lote, arriendo_s=arriendo_s, momento=reloj())


def asentar(fabrica, reloj, arriendo, ids, desenlace=Desenlace.DEPOSITADO):
    resultados = {i: Resultado(desenlace, reloj(), "motivo") for i in ids}
    with fabrica() as ses:
        return libro.asentar(ses, arriendo, resultados, rutas=RUTAS, retroceso=lambda n: 2.0 ** n)


def mandar(fabrica, reloj, desenlace=Desenlace.DEPOSITADO):
    """Una vuelta de despachador sin red: toma lo que haya y lo asienta con ese desenlace."""
    arriendo, envios = tomar(fabrica, reloj)
    asentar(fabrica, reloj, arriendo, [e.entrega_id for e in envios], desenlace)
    return envios


class Escena:
    """Acuse y un banco, cada uno con su base, conectados por una red que se puede cortar."""

    def __init__(self) -> None:
        self.reloj = Reloj()
        self.fabrica = nueva_bd()
        self.ajustes = ajustes()
        self.sin_firma = TestClient(crear_app(self.fabrica, self.ajustes, reloj=self.reloj))
        self.api = self.como("tienda")
        engine = crear_engine("sqlite+pysqlite:///:memory:")
        laboratorio_banco.Base.metadata.create_all(engine)
        self.banco = laboratorio_banco.Banco(
            "banco-norte", engine, self.sin_firma, "/v1/acuses", LLAVE, reloj=self.reloj)
        self.mensajero = Mensajero(httpx2.Client(transport=httpx2.MockTransport(self._al_banco)), RUTAS, self.reloj)
        self.el_banco_contesta_tarde = False

    def __enter__(self) -> Escena:
        self.sin_firma.__enter__()  # un solo ciclo de eventos para toda la escena: sin esto se crea uno por petición
        self.api.portal = self.sin_firma.portal
        return self

    def __exit__(self, *error) -> None:
        self.sin_firma.__exit__(*error)

    def como(self, quien: str) -> TestClient:
        """Un cliente HTTP que firma como ``quien``."""
        cliente = TestClient(self.sin_firma.app)
        cliente.auth = Firmante(quien, CLIENTES[quien][0], lambda: self.reloj().timestamp())
        cliente.portal = getattr(self.sin_firma, "portal", None)
        return cliente

    def _al_banco(self, peticion: httpx2.Request) -> httpx2.Response:
        motivo = self.banco.recibir(
            peticion.headers["idempotency-key"], int(peticion.headers["acuse-intento"]), json.loads(peticion.content))
        if self.el_banco_contesta_tarde:
            raise httpx2.ReadTimeout("contestó cuando ya nadie lo oía", request=peticion)
        return httpx2.Response(422, json={"motivo": motivo}) if motivo else httpx2.Response(202)

    def abonos(self) -> list[laboratorio_banco.Recibido]:
        with self.banco.fabrica() as ses:
            return list(ses.query(laboratorio_banco.Recibido))
