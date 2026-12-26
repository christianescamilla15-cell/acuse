"""Contrato contra la app EN PROCESO con Schemathesis: datos generados desde el OpenAPI.

Para cada operación del contrato, Schemathesis genera peticiones válidas e inválidas y
verifica que la app nunca responde 5xx, que cada código de estado y cada cuerpo están
documentados y cumplen su esquema, y que rechaza con 4xx lo que el contrato no admite.

Corre sobre ASGI (sin red ni servidor). Cada caso parte del escenario sembrado.
"""
from __future__ import annotations

import time

import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import CHECKS

from acuse.api.app import app
from acuse.servicio.api import crear_app
from acuse.servicio.firma import de_peticion, firmar

from apoyo import nueva_bd
from apoyo_servicio import CLIENTES, ajustes

esquema = schemathesis.openapi.from_asgi("/openapi.json", app)


class Firmado:
    """La app del servicio detrás de un cliente que firma lo que no venga firmado. Sin esto todo terminaría en 401 y
    las pruebas no pasarían de la puerta. Lo que Schemathesis firme a su manera llega como lo mandó."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and not any(k == b"acuse-firma" for k, _ in scope["headers"]):
            cuerpo, sigue = b"", True
            while sigue:
                mensaje = await receive()
                cuerpo, sigue = cuerpo + mensaje.get("body", b""), mensaje.get("more_body", False)
            encabezados = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
            quien = "operacion" if scope["path"].endswith(("/reintento", "/cierre")) else "tienda"
            contenido = de_peticion(scope["method"], scope["path"], encabezados.get("idempotency-key", ""), cuerpo)
            scope["headers"] = [*(h for h in scope["headers"] if h[0] != b"acuse-cliente"),
                                (b"acuse-cliente", quien.encode()),
                                (b"acuse-firma", firmar(CLIENTES[quien][0], contenido, time.time()).encode())]
            entero = iter([{"type": "http.request", "body": cuerpo, "more_body": False}])

            async def receive():
                return next(entero, {"type": "http.disconnect"})
        await self.app(scope, receive, send)


esquema_servicio = schemathesis.openapi.from_asgi("/openapi.json", Firmado(crear_app(nueva_bd(), ajustes())))


@esquema.parametrize()
@settings(max_examples=30, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)
def test_la_api_cumple_su_contrato(case):
    case.call_and_validate()


@esquema_servicio.parametrize()
@settings(max_examples=30, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)
def test_el_servicio_cumple_su_contrato(case):
    # Una petición bien formada se puede rechazar por negocio (no hay ruta, la clave ya se usó): eso no lo sabe el
    # esquema, así que aquí no se exige que todo lo «válido» se acepte. Lo demás, sí.
    case.call_and_validate(excluded_checks=[c for c in CHECKS.get_all() if c.__name__ == "positive_data_acceptance"])
