"""Lo que cruza de una pieza del servicio a otra. Sólo datos: nada aquí toca la base ni la red."""
from __future__ import annotations

import enum
import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from acuse.cifras import hash_fila


@dataclass(frozen=True)
class Pedido:
    """Un trabajo tal como lo pidió el cliente, con la clave que lo hace único."""

    clave: str
    referencia: str
    importe: Decimal                 # siempre con dos decimales: el servicio no redondea dinero ajeno
    moneda: str
    atributos: dict[str, str] = field(default_factory=dict)
    cliente: str | None = None       # quién lo pidió; no viaja al receptor

    @property
    def carga(self) -> str:
        """El cuerpo que viajará al receptor, idéntico en cada intento. También decide si dos pedidos son el mismo."""
        return json.dumps(
            {
                "referencia": self.referencia,
                "importe": f"{self.importe:.2f}",
                "moneda": self.moneda,
                "atributos": self.atributos,
            },
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )

    @property
    def huella(self) -> str:
        """Lo que el receptor debe poder reproducir a partir de lo que GUARDÓ, no de lo que le llegó."""
        return hash_fila(self.referencia, self.importe, self.moneda)

    @property
    def centavos(self) -> int:
        return int(self.importe.scaleb(2))


@dataclass(frozen=True)
class Envio:
    """Una entrega tomada por un despachador para mandarla ahora."""

    entrega_id: str
    canal: str
    carga: bytes
    intento: int


class Desenlace(str, enum.Enum):
    DEPOSITADO = "depositado"        # el receptor contestó que sí; todavía NO es una entrega
    FALLA = "falla"                  # no contestó, o contestó algo que no es sobre esta entrega: se reintenta
    RECHAZO = "rechazo"              # contestó que ésta, así, nunca la va a aceptar: espera a una persona


@dataclass(frozen=True)
class Resultado:
    desenlace: Desenlace
    momento: datetime
    detalle: str = ""


@dataclass(frozen=True)
class Acuse:
    entrega_id: str
    huella: str


class RespuestaAcuse(str, enum.Enum):
    """Qué pasó con cada acuse. El receptor decide con esto si ya terminó o debe volver a avisar."""

    ACUSADA = "acusada"
    YA_ACUSADA = "ya_acusada"
    AUN_NO_ENVIADA = "aun_no_enviada"      # llegó antes de que asentáramos el envío: que lo repita en un momento
    TARDIA = "tardia"                      # venció y se está volviendo a mandar: el reenvío la cierra
    HUELLA_DISTINTA = "huella_distinta"    # recibió otra cosa: NO es la entrega que se le mandó
    DESCONOCIDA = "desconocida"            # a él nadie se la mandó


__all__ = ["Acuse", "Desenlace", "Envio", "Pedido", "RespuestaAcuse", "Resultado"]
