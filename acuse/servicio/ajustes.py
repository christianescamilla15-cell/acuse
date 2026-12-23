"""Ajustes del servicio: se leen del entorno una vez y se validan ANTES de arrancar.

Un proceso con una configuración imposible no debe arrancar y fallar después. Si se niega a arrancar, Kubernetes
deja atendiendo a los pods anteriores y Helm regresa la versión; si arranca «casi bien», el daño lo hace en silencio.
"""
from __future__ import annotations

import json
import socket
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from acuse.modelo import ReglaRuteo
from acuse.ruteo import Enrutador

LLAVE_MINIMA = 32      # bytes: una llave HMAC-SHA256 más corta que su salida sólo resta


class AjusteInvalido(ValueError):
    """La configuración no permite cumplir lo que el servicio promete."""


@dataclass(frozen=True)
class CanalHTTP:
    """A dónde se manda y cuánto se espera el acuse antes de volver a mandar."""

    nombre: str
    url: str
    plazo_acuse_s: int


class Rutas:
    """Las reglas de ruteo de siempre, más la dirección real de cada canal."""

    def __init__(self, canales: list[CanalHTTP], reglas: list[ReglaRuteo]) -> None:
        self.canales = {c.nombre: c for c in canales}
        for canal in canales:
            if not canal.url.startswith(("http://", "https://")):
                raise AjusteInvalido(f"El canal «{canal.nombre}» no trae una dirección HTTP: {canal.url!r}.")
            if canal.plazo_acuse_s <= 0:
                raise AjusteInvalido(f"El canal «{canal.nombre}» necesita un plazo de acuse mayor que cero.")
        sin_canal = sorted({r.canal for r in reglas} - self.canales.keys())
        if sin_canal:
            raise AjusteInvalido(f"Hay reglas que llevan a canales que nadie declaró: {', '.join(sin_canal)}.")
        self._enrutador = Enrutador(reglas)

    @classmethod
    def desde_json(cls, texto: str) -> Rutas:
        try:
            datos = json.loads(texto)
            canales = [
                CanalHTTP(nombre, str(c["url"]), int(c["plazo_acuse_s"])) for nombre, c in datos["canales"].items()]
            reglas = [
                ReglaRuteo(r["nombre"], r["canal"], dict(r["cuando"]), int(r.get("prioridad", 100)))
                for r in datos["reglas"]
            ]
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise AjusteInvalido(f"El archivo de rutas no se entiende: {type(exc).__name__}: {exc}") from exc
        return cls(canales, reglas)

    def resolver(self, referencia: str, atributos: dict[str, str]) -> CanalHTTP:
        """El canal que toca, o ``SinRutaAplicable``: aquí tampoco hay canal por omisión."""
        return self.canales[self._enrutador.resolver(referencia, atributos).canal]


@dataclass(frozen=True)
class Ajustes:
    bd: str
    rutas: Rutas
    llave_acuses: bytes = b""
    canal: str | None = None         # el que atiende ESTE despachador; None = todos
    lote: int = 40                   # cuántas toma de una vez
    hilos: int = 10                  # cuántas manda al mismo tiempo
    espera_http_s: float = 3.0       # cuánto espera a que el receptor conteste
    arriendo_s: float = 30.0         # cuánto tiempo son suyas antes de que otro pueda tomarlas
    pausa_s: float = 0.25            # descanso cuando no hay nada
    retroceso_s: float = 1.0         # primer reintento tras una falla; se duplica en cada una
    retroceso_max_s: float = 30.0
    quien: str = "local"
    puerto: int = 8000

    def __post_init__(self) -> None:
        if self.lote < 1 or self.hilos < 1:
            raise AjusteInvalido("ACUSE_LOTE y ACUSE_HILOS deben ser de al menos 1.")
        # Peor caso: cada tanda de `hilos` envíos agota su espera. Si el arriendo venciera antes, otro proceso
        # tomaría lo que éste aún está mandando: no se pierde ni se paga doble (ver libro.asentar), pero se trabaja
        # doble justo cuando el receptor está lento.
        tandas = -(-self.lote // self.hilos)
        if tandas * self.espera_http_s >= self.arriendo_s:
            raise AjusteInvalido(
                f"El arriendo ({self.arriendo_s:g} s) no alcanza para el peor caso de un lote: {tandas} tandas de "
                f"{self.espera_http_s:g} s. Sube ACUSE_ARRIENDO_S o baja ACUSE_LOTE."
            )
        if self.canal is not None and self.canal not in self.rutas.canales:
            raise AjusteInvalido(f"ACUSE_CANAL=«{self.canal}» no está en el archivo de rutas.")

    @classmethod
    def desde_entorno(cls, env: Mapping[str, str]) -> Ajustes:
        def obligatorio(nombre: str) -> str:
            valor = env.get(nombre, "").strip()
            if not valor:
                raise AjusteInvalido(f"Falta {nombre}.")
            return valor

        def numero(nombre: str, omision: float) -> float:
            try:
                return float(env.get(nombre, omision))
            except ValueError as exc:
                raise AjusteInvalido(f"{nombre}={env[nombre]!r} no es un número.") from exc

        llave = env.get("ACUSE_LLAVE_ACUSES", "").encode()
        if llave and len(llave) < LLAVE_MINIMA:
            raise AjusteInvalido(f"ACUSE_LLAVE_ACUSES necesita al menos {LLAVE_MINIMA} bytes.")
        return cls(
            bd=url_de_sqlalchemy(obligatorio("ACUSE_BD")),
            rutas=Rutas.desde_json(Path(obligatorio("ACUSE_RUTAS")).read_text(encoding="utf-8")),
            llave_acuses=llave,
            canal=env.get("ACUSE_CANAL") or None,
            lote=int(numero("ACUSE_LOTE", cls.lote)),
            hilos=int(numero("ACUSE_HILOS", cls.hilos)),
            espera_http_s=numero("ACUSE_ESPERA_HTTP_S", cls.espera_http_s),
            arriendo_s=numero("ACUSE_ARRIENDO_S", cls.arriendo_s),
            quien=env.get("HOSTNAME") or socket.gethostname(),
            puerto=int(numero("ACUSE_PUERTO", cls.puerto)),
        )


def url_de_sqlalchemy(url: str) -> str:
    """El operador de PostgreSQL entrega ``postgresql://…``; SQLAlchemy necesita saber además el controlador."""
    for prefijo in ("postgresql://", "postgres://"):
        if url.startswith(prefijo):
            return "postgresql+psycopg://" + url[len(prefijo):]
    return url


__all__ = ["AjusteInvalido", "Ajustes", "CanalHTTP", "Rutas", "url_de_sqlalchemy"]
