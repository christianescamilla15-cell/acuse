"""Mandar una entrega por HTTP y traducir lo que contestó el receptor. Nunca lanza: fallar también es un resultado."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import httpx2

from acuse.modelo import ahora
from acuse.servicio.ajustes import Rutas
from acuse.servicio.mensajes import Desenlace, Envio, Resultado

# Lo único que aparta una entrega es que el receptor hable de ELLA: ilegible, demasiado grande, de un tipo que no toma o
# con un dato que no le sirve. Cualquier otra respuesta habla de él o del camino (la dirección cambió, no nos reconoce,
# está ocupado con esta misma clave) y afecta a todas: apartarlas obligaría a reabrirlas una por una al arreglarse.
ASI_NUNCA = frozenset({400, 413, 415, 422})


class Mensajero:
    def __init__(self, cliente: httpx2.Client, rutas: Rutas, reloj: Callable[[], datetime] = ahora) -> None:
        self.cliente, self.rutas, self.reloj = cliente, rutas, reloj

    def enviar(self, envio: Envio) -> Resultado:
        try:
            with self.cliente.stream(
                "POST", self.rutas.canales[envio.canal].url,
                content=envio.carga,
                headers={
                    "Content-Type": "application/json",
                    # La misma en cada intento: con ella el receptor reconoce lo que ya tiene.
                    "Idempotency-Key": envio.entrega_id,
                    "Acuse-Intento": str(envio.intento),
                },
            ) as respuesta:
                codigo = respuesta.status_code
                # El cuerpo no se usa, y leerlo sería esperar sin tope: uno que nunca acaba detendría al despachador. Si
                # viene vacío sí se «lee», porque no hay nada que esperar y así la conexión sirve para el siguiente.
                if respuesta.headers.get("content-length") == "0":
                    respuesta.read()
        except httpx2.HTTPError as exc:
            # Sin respuesta no se sabe si llegó. Se reintenta con la misma clave, así que da igual.
            return Resultado(Desenlace.FALLA, self.reloj(), f"Sin respuesta del receptor: {type(exc).__name__}.")
        momento = self.reloj()
        if 200 <= codigo < 300:
            return Resultado(Desenlace.DEPOSITADO, momento)
        if codigo in ASI_NUNCA:
            return Resultado(
                Desenlace.RECHAZO, momento, f"El receptor contestó {codigo}: repetirlo igual no lo va a arreglar.")
        return Resultado(Desenlace.FALLA, momento, f"El receptor contestó {codigo}.")


__all__ = ["Mensajero"]
