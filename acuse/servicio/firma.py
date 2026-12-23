"""Firma de los acuses: sin saber QUIÉN confirma, un acuse no prueba nada.

El receptor firma el cuerpo EXACTO que manda y la hora en que lo hace, con una llave que sólo él y Acuse conocen. Cada
receptor tiene la suya: con una compartida, la firma probaría que es uno de ellos, pero no cuál.

    Acuse-Firma: t=1766480000,v1=<HMAC-SHA256 en hexadecimal de "t.cuerpo">

La hora va dentro de lo firmado: una petición legítima capturada no se puede repetir pasada la tolerancia.
"""
from __future__ import annotations

import hashlib
import hmac
import re

ENCABEZADO = "Acuse-Firma"
TOLERANCIA_S = 300
_FORMATO = re.compile(r"^t=(\d{1,12}),v1=([0-9a-f]{64})$")


class FirmaInvalida(ValueError):
    """El acuse no viene de quien dice, o viene de hace demasiado."""


def firmar(llave: bytes, cuerpo: bytes, momento: float) -> str:
    t = int(momento)
    return f"t={t},v1={_hmac(llave, t, cuerpo)}"


def verificar(llave: bytes, cuerpo: bytes, encabezado: str | None, momento: float) -> None:
    if not llave:
        raise FirmaInvalida("No hay llave para ese receptor: no se le puede creer ningún acuse.")
    partes = _FORMATO.match(encabezado or "")
    if partes is None:
        raise FirmaInvalida(f"Falta el encabezado {ENCABEZADO} o no tiene la forma t=…,v1=….")
    t = int(partes.group(1))
    if not hmac.compare_digest(_hmac(llave, t, cuerpo), partes.group(2)):
        raise FirmaInvalida("La firma no corresponde a este contenido.")
    if abs(momento - t) > TOLERANCIA_S:
        raise FirmaInvalida(f"La firma es de hace más de {TOLERANCIA_S} s.")


def _hmac(llave: bytes, t: int, cuerpo: bytes) -> str:
    return hmac.new(llave, str(t).encode() + b"." + cuerpo, hashlib.sha256).hexdigest()


__all__ = ["ENCABEZADO", "TOLERANCIA_S", "FirmaInvalida", "firmar", "verificar"]
