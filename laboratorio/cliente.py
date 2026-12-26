"""Cómo firma sus peticiones un cliente de Acuse. Es también el ejemplo para quien escriba el suyo.

    httpx2.Client(base_url=…, auth=Firmante("tienda", llave))

Calcula la firma con las reglas del contrato, sin importar nada del servicio: si dejaran de coincidir, se nota.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any


class Firmante:
    """Se pone como ``auth`` del cliente HTTP, que lo llama con cada petición ya armada."""

    def __init__(self, cliente: str, llave: bytes, reloj: Callable[[], float] = time.time) -> None:
        self.cliente, self.llave, self.reloj = cliente, llave, reloj

    def __call__(self, peticion: Any) -> Any:
        hora, clave = int(self.reloj()), peticion.headers.get("Idempotency-Key", "")
        firmado = f"{hora}.{peticion.method}\n{peticion.url.path}\n{clave}\n".encode() + peticion.content
        peticion.headers["Acuse-Cliente"] = self.cliente
        peticion.headers["Acuse-Firma"] = f"t={hora},v1={hmac.new(self.llave, firmado, hashlib.sha256).hexdigest()}"
        return peticion


__all__ = ["Firmante"]
