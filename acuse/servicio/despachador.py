"""El despachador: tomar, mandar, asentar, y otra vez.

No guarda nada en memoria que haga falta: si muere en cualquier punto, lo que tenía tomado se libera al vencer su
arriendo y lo sigue otra réplica. Hay uno por canal para que un receptor lento sólo se atrase a sí mismo.
"""
from __future__ import annotations

import logging
import random
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from acuse.modelo import ahora
from acuse.servicio import libro
from acuse.servicio.ajustes import Ajustes
from acuse.servicio.envio import Mensajero
from acuse.servicio.medidas import TIPO, Medidas

log = logging.getLogger("acuse.despachador")


def retroceso(ajustes: Ajustes, azar: Callable[[], float] = random.random) -> Callable[[int], float]:
    """Espera antes del siguiente intento: se duplica en cada falla, con tope, y con azar para que cien entregas que
    fallaron juntas no vuelvan juntas."""
    def segundos(intentos: int) -> float:
        techo = min(ajustes.retroceso_max_s, ajustes.retroceso_s * 2 ** min(intentos - 1, 16))
        return techo * (0.5 + azar() / 2)
    return segundos


class Despachador:
    def __init__(
        self, fabrica: sessionmaker, ajustes: Ajustes, mensajero: Mensajero, medidas: Medidas,
        reloj: Callable[[], datetime] = ahora,
    ) -> None:
        self.fabrica, self.ajustes, self.mensajero = fabrica, ajustes, mensajero
        self.medidas, self.reloj = medidas, reloj
        self.parar = threading.Event()
        self.ultima_vuelta = reloj()
        self._retroceso = retroceso(ajustes)
        self._canal = ajustes.canal or "todos"

    def vuelta(self, hilos: ThreadPoolExecutor) -> int:
        """Una pasada completa. Devuelve cuántas mandó."""
        a = self.ajustes
        with self.fabrica() as ses:
            arriendo, envios = libro.tomar(
                ses, canal=a.canal, quien=a.quien, lote=a.lote, arriendo_s=a.arriendo_s, momento=self.reloj())
        if not envios:
            return 0
        # Se manda con la transacción ya cerrada: un receptor lento no debe tener candados tomados en la base.
        resultados = dict(zip((e.entrega_id for e in envios), hilos.map(self.mensajero.enviar, envios), strict=True))
        with self.fabrica() as ses:
            asiento = libro.asentar(ses, arriendo, resultados, rutas=a.rutas, retroceso=self._retroceso)
        for (canal, desenlace), veces in Counter(
            (e.canal, resultados[e.entrega_id].desenlace.value) for e in envios
        ).items():
            self.medidas.envios.labels(canal, desenlace).inc(veces)
        if asiento.perdidas:
            self.medidas.arriendos_perdidos.labels(self._canal).inc(asiento.perdidas)
            log.warning("%d resultados descartados: su arriendo ya era de otro", asiento.perdidas)
        return len(envios)

    def correr(self) -> None:
        """Hasta que pidan parar. Lo ya tomado se termina de mandar y de asentar antes de salir."""
        with ThreadPoolExecutor(self.ajustes.hilos, thread_name_prefix="envio") as hilos:
            while not self.parar.is_set():
                try:
                    hizo = self.vuelta(hilos)
                except DBAPIError as exc:
                    # Sin base no hay nada que asentar: lo tomado se libera solo al vencer su arriendo.
                    self.medidas.tropiezos.labels(self._canal).inc()
                    log.warning("la base no respondió (%s); se sigue intentando", type(exc.orig).__name__)
                    hizo = 0
                    self.parar.wait(1.0)
                self.ultima_vuelta = self.reloj()
                if not hizo:
                    self.parar.wait(self.ajustes.pausa_s)
        log.info("parado sin nada a medias")

    def vivo(self) -> bool:
        """¿Sigue dando vueltas? También cuenta la vuelta que no encontró base: reiniciar este proceso no la levanta."""
        limite = self.ajustes.arriendo_s * 2
        return (self.reloj() - self.ultima_vuelta).total_seconds() < limite


def atender_salud(despachador: Despachador, puerto: int) -> ThreadingHTTPServer:
    """``/salud`` y ``/metrics`` en un hilo aparte."""
    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # así lo llama http.server
            if self.path == "/metrics":
                self._contestar(200, despachador.medidas.texto(), TIPO)
            elif self.path == "/salud":
                vivo = despachador.vivo()
                self._contestar(200 if vivo else 503, b"vivo\n" if vivo else b"detenido\n", "text/plain")
            else:
                self._contestar(404, b"", "text/plain")

        def _contestar(self, codigo: int, cuerpo: bytes, tipo: str) -> None:
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *_: object) -> None:
            pass                    # una línea por cada consulta de Prometheus taparía lo que sí importa

    servidor = ThreadingHTTPServer(("", puerto), Manejador)  # dentro del pod; quién entra lo decide la red
    threading.Thread(target=servidor.serve_forever, name="salud", daemon=True).start()
    return servidor


__all__ = ["Despachador", "atender_salud", "retroceso"]
