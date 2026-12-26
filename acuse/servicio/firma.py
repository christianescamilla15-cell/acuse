"""Firmas: sin saber QUIÉN pide un pago o quién lo confirma, lo demás no prueba nada.

Los dos lados firman igual, con la hora adentro y una llave que sólo ellos y Acuse conocen. Cada quien tiene la suya:
con una compartida, la firma probaría que es uno de ellos, pero no cuál.

    Acuse-Firma: t=1766480000,v1=<HMAC-SHA256 en hexadecimal de "t.contenido">

    el receptor   su contenido es el cuerpo EXACTO que manda; quién es viene ahí mismo
    el cliente    además del cuerpo firma el método, la ruta y la clave (``de_peticion``), y dice quién es en
                  ``Acuse-Cliente``

Si sólo firmara el cuerpo, quien viera pasar una petición podría cambiarle la clave y hacer dos pagos de uno.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Collection

ENCABEZADO = "Acuse-Firma"
CLIENTE = "Acuse-Cliente"
TOLERANCIA_S = 300
_FORMATO = re.compile(r"^t=(\d{1,12}),v1=([0-9a-f]{64})$")


class FirmaInvalida(ValueError):
    """No viene de quien dice, o viene de hace demasiado."""


def de_peticion(metodo: str, ruta: str, clave: str, cuerpo: bytes) -> bytes:
    """Lo que firma un cliente: un renglón por dato y al final el cuerpo. Sin clave o sin cuerpo, van vacíos."""
    return "\n".join((metodo, ruta, clave, "")).encode() + cuerpo


def firmar(llave: bytes, contenido: bytes, momento: float) -> str:
    t = int(momento)
    return f"t={t},v1={_hmac(llave, t, contenido)}"


def verificar(llaves: Collection[bytes], contenido: bytes, encabezado: str | None, momento: float) -> None:
    """Vale con cualquiera de sus llaves: mientras cambia de una a otra tiene dos. De un desconocido no hay ninguna, y
    se le contesta lo mismo que a una firma mala: la respuesta no dice quiénes existen."""
    partes = _FORMATO.match(encabezado or "")
    if partes is None:
        raise FirmaInvalida(f"Falta el encabezado {ENCABEZADO} o no tiene la forma t=…,v1=….")
    t = int(partes.group(1))
    if not any(hmac.compare_digest(_hmac(llave, t, contenido), partes.group(2)) for llave in llaves):
        raise FirmaInvalida("La firma no es de quien dice ser, o lo firmado cambió.")
    if abs(momento - t) > TOLERANCIA_S:
        raise FirmaInvalida(f"La firma es de hace más de {TOLERANCIA_S} s.")


def _hmac(llave: bytes, t: int, contenido: bytes) -> str:
    return hmac.new(llave, str(t).encode() + b"." + contenido, hashlib.sha256).hexdigest()


__all__ = ["CLIENTE", "ENCABEZADO", "TOLERANCIA_S", "FirmaInvalida", "de_peticion", "firmar", "verificar"]
