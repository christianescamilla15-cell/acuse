"""Contrato contra la app EN PROCESO con Schemathesis: datos generados desde el OpenAPI.

Para cada operación del contrato, Schemathesis genera peticiones válidas e inválidas y
verifica que la app nunca responde 5xx, que cada código de estado y cada cuerpo están
documentados y cumplen su esquema, y que rechaza con 4xx lo que el contrato no admite.

Corre sobre ASGI (sin red ni servidor). Cada caso parte del escenario sembrado.
"""
from __future__ import annotations

import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import CHECKS

from acuse.api.app import app
from acuse.servicio.api import crear_app

from apoyo import nueva_bd
from apoyo_servicio import ajustes

esquema = schemathesis.openapi.from_asgi("/openapi.json", app)
esquema_servicio = schemathesis.openapi.from_asgi("/openapi.json", crear_app(nueva_bd(), ajustes()))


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
