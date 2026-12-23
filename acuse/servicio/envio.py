"""Mandar una entrega por HTTP y traducir lo que contestó el receptor. Nunca lanza: fallar también es un resultado."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import httpx2

from acuse.modelo import ahora
from acuse.servicio.ajustes import Rutas
from acuse.servicio.mensajes import Desenlace, Envio, Resultado

# 4xx que sí se quitan esperando; los demás dicen «así nunca».
TRANSITORIOS = frozenset({408, 425, 429})


class Mensajero:
    def __init__(self, cliente: httpx2.Client, rutas: Rutas, reloj: Callable[[], datetime] = ahora) -> None:
        self.cliente, self.rutas, self.reloj = cliente, rutas, reloj

    def enviar(self, envio: Envio) -> Resultado:
        try:
            respuesta = self.cliente.post(
                self.rutas.canales[envio.canal].url,
                content=envio.carga,
                headers={
                    "Content-Type": "application/json",
                    # La misma en cada intento: con ella el receptor reconoce lo que ya tiene.
                    "Idempotency-Key": envio.entrega_id,
                    "Acuse-Intento": str(envio.intento),
                },
            )
        except httpx2.HTTPError as exc:
            # Sin respuesta no se sabe si llegó. Se reintenta con la misma clave, así que da igual.
            return Resultado(Desenlace.FALLA, self.reloj(), f"Sin respuesta del receptor: {type(exc).__name__}.")
        momento, codigo = self.reloj(), respuesta.status_code
        if 200 <= codigo < 300:
            return Resultado(Desenlace.DEPOSITADO, momento)
        if codigo in TRANSITORIOS or codigo >= 500:
            return Resultado(Desenlace.FALLA, momento, f"El receptor contestó {codigo}.")
        return Resultado(
            Desenlace.RECHAZO, momento, f"El receptor contestó {codigo}: repetirlo igual no lo va a arreglar.")


__all__ = ["Mensajero"]
