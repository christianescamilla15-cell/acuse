"""Si la base acaba de no contestar, se dice de inmediato en vez de poner a esperar a todos.

Mientras la base cambia de primaria, cada petición que la espera ocupa un hilo varios segundos. Con unas decenas se
acaban los hilos y deja de contestar hasta lo que no la necesita: en la primera corrida del laboratorio las medidas se
quedaron calladas 20 segundos, justo los que importaban. Con el circuito abierto, una petición pregunta si la base ya
volvió y a las demás se les contesta en el momento.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


class CircuitoAbierto(Exception):
    """La base acaba de no contestar y a ésta ni se le preguntó: es seguro repetir."""


class Cortacircuitos:
    def __init__(self, descanso_s: float = 0.5, reloj: Callable[[], float] = time.monotonic) -> None:
        self._descanso_s, self._reloj = descanso_s, reloj
        self._candado = threading.Lock()
        self._abierto_hasta: float | None = None            # nulo: cerrado, pasan todas
        self._abierto_desde = 0.0
        self._ultimo_exito = self._ultima_falla = -math.inf

    def pasar(self) -> float:
        """La hora a la que pasó, o `CircuitoAbierto`. Al terminar se devuelve en `sirvio` o en `fallo`."""
        with self._candado:
            ahora = self._reloj()
            if self._abierto_hasta is not None:
                if ahora < self._abierto_hasta:
                    raise CircuitoAbierto
                # Ésta va a preguntar. Si se tarda, tras otro descanso va otra: nadie depende de que ella regrese.
                self._abierto_hasta = ahora + self._descanso_s
            return ahora

    # Un desenlace sólo cuenta si empezó después del último contrario. La petición que se quedó colgada de la primaria
    # muerta falla segundos más tarde, cuando ya contesta la nueva: esa falla habla de una base que ya no está.

    def sirvio(self, paso: float) -> None:
        with self._candado:
            if paso < self._ultima_falla:
                return
            self._ultimo_exito = self._reloj()
            if self._abierto_hasta is not None:
                self._abierto_hasta = None
                log.warning("la base volvió después de %.1f s", self._ultimo_exito - self._abierto_desde)

    def fallo(self, paso: float) -> None:
        with self._candado:
            if paso < self._ultimo_exito:
                return
            self._ultima_falla = self._reloj()
            if self._abierto_hasta is None:
                self._abierto_desde = self._ultima_falla
                log.warning("la base no contesta: se responde 503 sin preguntarle, salvo una petición cada %g s",
                            self._descanso_s)
            self._abierto_hasta = self._ultima_falla + self._descanso_s


__all__ = ["CircuitoAbierto", "Cortacircuitos"]
