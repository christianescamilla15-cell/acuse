"""Ajustes del servicio: se leen del entorno una vez y se validan ANTES de arrancar.

Un proceso con una configuración imposible no debe arrancar y fallar después. Si se niega a arrancar, Kubernetes
deja atendiendo a los pods anteriores y Helm regresa la versión; si arranca «casi bien», el daño lo hace en silencio.
"""
from __future__ import annotations

import json
import socket
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from acuse.modelo import ReglaRuteo
from acuse.ruteo import Enrutador

LLAVE_MINIMA = 32      # bytes: una llave HMAC-SHA256 más corta que su salida sólo resta
OPERACION = "operacion"   # quien reabre y cierra lo apartado: ve todas las entregas y no puede pedir pagos
ESPERAS_POR_ENVIO = 3  # conectar, escribir y oír la respuesta: el tope de httpx2 es para cada una, no para el envío


Llaves = Mapping[str, tuple[bytes, ...]]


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
    llaves_acuses: Llaves = field(default_factory=dict, repr=False)      # las de cada receptor
    llaves_clientes: Llaves = field(default_factory=dict, repr=False)    # las de cada quien que puede pedir
    canal: str | None = None         # el que atiende ESTE despachador; None = todos
    lote: int = 20                   # cuántas toma de una vez
    hilos: int = 10                  # cuántas manda al mismo tiempo
    espera_http_s: float = 3.0       # cuánto espera al receptor en cada paso de un envío
    arriendo_s: float = 30.0         # cuánto tiempo son suyas antes de que otro pueda tomarlas
    pausa_s: float = 0.25            # descanso cuando no hay nada
    retroceso_s: float = 1.0         # primer reintento tras una falla; se duplica en cada una
    retroceso_max_s: float = 30.0
    quien: str = "local"
    puerto: int = 8000

    def __post_init__(self) -> None:
        if self.lote < 1 or self.hilos < 1:
            raise AjusteInvalido("ACUSE_LOTE y ACUSE_HILOS deben ser de al menos 1.")
        # Cada tanda de `hilos` envíos agota todas sus esperas. Si el arriendo venciera antes, otro proceso tomaría lo
        # que éste aún está mandando: no se pierde ni se paga doble (ver libro.asentar), pero se trabaja doble justo
        # cuando el receptor está lento.
        tandas, por_tanda = -(-self.lote // self.hilos), ESPERAS_POR_ENVIO * self.espera_http_s
        if tandas * por_tanda >= self.arriendo_s:
            raise AjusteInvalido(
                f"El arriendo ({self.arriendo_s:g} s) no alcanza para un lote si el receptor está lento: {tandas} "
                f"tandas de {por_tanda:g} s. Sube ACUSE_ARRIENDO_S o baja ACUSE_LOTE."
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

        rutas = Rutas.desde_json(Path(obligatorio("ACUSE_RUTAS")).read_text(encoding="utf-8"))
        # Sólo la API verifica firmas: al despachador no se le da ninguna llave.
        acuses, clientes = env.get("ACUSE_LLAVES_ACUSES"), env.get("ACUSE_LLAVES_CLIENTES")
        return cls(
            bd=url_de_sqlalchemy(obligatorio("ACUSE_BD")),
            rutas=rutas,
            llaves_acuses=leer_llaves(Path(acuses), rutas.canales) if acuses else {},
            llaves_clientes=leer_llaves(Path(clientes), [OPERACION]) if clientes else {},
            canal=env.get("ACUSE_CANAL") or None,
            lote=int(numero("ACUSE_LOTE", cls.lote)),
            hilos=int(numero("ACUSE_HILOS", cls.hilos)),
            espera_http_s=numero("ACUSE_ESPERA_HTTP_S", cls.espera_http_s),
            arriendo_s=numero("ACUSE_ARRIENDO_S", cls.arriendo_s),
            quien=env.get("HOSTNAME") or socket.gethostname(),
            puerto=int(numero("ACUSE_PUERTO", cls.puerto)),
        )


    def para_la_api(self) -> Ajustes:
        """La API es la única puerta: sin las llaves de alguno de los dos lados contestaría 401 a todo."""
        if faltan := [n for n, llaves in (("ACUSE_LLAVES_ACUSES", self.llaves_acuses),
                                          ("ACUSE_LLAVES_CLIENTES", self.llaves_clientes)) if not llaves]:
            raise AjusteInvalido(f"Falta {' y '.join(faltan)}: la API no sabría a quién creerle.")
        return self


def leer_llaves(carpeta: Path, necesarios: Iterable[str]) -> Llaves:
    """Un archivo por cada quien, con su nombre: así monta Kubernetes un secreto. Lo que empieza con punto es suyo.

    Adentro va su llave, o dos en renglones aparte mientras cambia de una a otra: así ninguna petición se queda fuera.
    """
    llaves = {a.name: tuple(a.read_bytes().split()) for a in carpeta.iterdir() if not a.name.startswith(".")}
    if sin_llave := sorted(n for n in necesarios if not llaves.get(n)):
        raise AjusteInvalido(f"Sin su llave, a nadie se le podría creer que es: {', '.join(sin_llave)}.")
    if cortas := sorted(n for n, suyas in llaves.items() if min(map(len, suyas), default=0) < LLAVE_MINIMA):
        raise AjusteInvalido(f"Una llave necesita al menos {LLAVE_MINIMA} bytes. Más corta: {', '.join(cortas)}.")
    todas = [llave for suyas in llaves.values() for llave in suyas]
    if len(set(todas)) < len(todas):
        raise AjusteInvalido("Hay una llave repetida: quien la tenga podría hacerse pasar por otro.")
    return llaves


def url_de_sqlalchemy(url: str) -> str:
    """El operador de PostgreSQL entrega ``postgresql://…``; SQLAlchemy necesita saber además el controlador."""
    for prefijo in ("postgresql://", "postgres://"):
        if url.startswith(prefijo):
            return "postgresql+psycopg://" + url[len(prefijo):]
    return url


__all__ = ["OPERACION", "AjusteInvalido", "Ajustes", "CanalHTTP", "Llaves", "Rutas", "leer_llaves", "url_de_sqlalchemy"]
