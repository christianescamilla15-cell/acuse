"""Lo que el servicio publica para Prometheus.

La medida que importa no es cuántos se mandaron: es **cuánto lleva esperando el más viejo sin confirmar**. Se lee de
la base cada vez que alguien pregunta, no de un contador: así crece también cuando los despachadores están muertos,
que es cuando un contador de «enviados» se queda quieto sin que nadie lo note.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily

from acuse.servicio.libro import Pendiente
from acuse.servicio.mensajes import RespuestaAcuse

log = logging.getLogger("acuse.medidas")
TIPO = CONTENT_TYPE_LATEST


class Medidas:
    """Un registro por proceso (y uno por prueba: nada es global)."""

    def __init__(self) -> None:
        self.registro = CollectorRegistry()
        self.trabajos = Counter(
            "acuse_trabajos", "Trabajos pedidos, por lo que se contestó.", ["resultado"], registry=self.registro)
        self.aceptados = Counter(
            "acuse_aceptados", "Trabajos nuevos aceptados, por canal.", ["canal"], registry=self.registro)
        self.acuses = Counter(
            "acuse_acuses", "Acuses recibidos, por lo que se contestó.", ["respuesta"], registry=self.registro)
        self.confirmacion = Histogram(
            "acuse_confirmacion_segundos", "De aceptado a confirmado por el receptor.", ["canal"],
            buckets=(0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 900), registry=self.registro)
        self.http = Histogram(
            "acuse_http_segundos", "Peticiones atendidas.", ["metodo", "ruta", "codigo"],
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5), registry=self.registro)
        self.envios = Counter(
            "acuse_envios", "Intentos de envío, por lo que contestó el receptor.", ["canal", "desenlace"],
            registry=self.registro)
        self.arriendos_perdidos = Counter(
            "acuse_arriendos_perdidos", "Resultados descartados: otro proceso ya tenía la entrega.", ["canal"],
            registry=self.registro)
        self.tropiezos = Counter(
            "acuse_despachador_tropiezos", "Vueltas del despachador que no pudieron usar la base.", ["canal"],
            registry=self.registro)

    def vigilar(self, canales: Iterable[str], leer: Callable[[], list[Pendiente]]) -> None:
        """Lo que publica la API, desde el primer segundo.

        Un contador que aparece cuando ocurre el primer caso nace valiendo 1, y para Prometheus nunca subió: la alarma
        se perdería justo el primero. Por eso los que importan existen en cero desde antes.
        """
        canales = sorted(canales)
        for respuesta in (*(r.value for r in RespuestaAcuse), "firma_invalida"):
            self.acuses.labels(respuesta)
        for canal in canales:
            self.aceptados.labels(canal)
            self.confirmacion.labels(canal)
        for codigo in ("202", "503"):
            self.http.labels("POST", "/v1/trabajos", codigo)
        self.registro.register(_LibroAbierto(canales, leer))

    def texto(self) -> bytes:
        return generate_latest(self.registro)


class _LibroAbierto:
    """Lee lo pendiente en el momento en que Prometheus pregunta."""

    def __init__(self, canales: list[str], leer: Callable[[], list[Pendiente]]) -> None:
        self.canales, self.leer = canales, leer

    def describe(self) -> list:
        return []        # sin esto, registrar el colector consultaría la base antes de que el servicio arranque

    def collect(self):
        legible = GaugeMetricFamily("acuse_libro_legible", "1 si se pudo leer lo pendiente; 0 si no se sabe.")
        try:
            filas = self.leer()
        except Exception as exc:  # cualquier falla significa lo mismo aquí: no se sabe
            log.warning("no se pudo leer lo pendiente: %s", type(exc).__name__)
            legible.add_metric([], 0)
            yield legible
            return
        legible.add_metric([], 1)
        yield legible

        abiertas = GaugeMetricFamily("acuse_pendientes", "Aceptadas sin confirmar.", labels=["canal"])
        apartadas = GaugeMetricFamily(
            "acuse_apartadas", "Esperan a una persona: no se reintentan solas.", labels=["canal"])
        antigua = GaugeMetricFamily(
            "acuse_pendiente_mas_antigua_segundos", "Edad de la más vieja sin confirmar que se sigue intentando.",
            labels=["canal"])
        dinero = GaugeMetricFamily(
            "acuse_pendientes_centavos", "Importe sin confirmar, en centavos.", labels=["canal", "moneda"])
        # Los canales sin pendientes se publican en cero: «no hay» y «no sé» no se pueden ver igual.
        for canal in sorted({*self.canales, *(f.canal for f in filas)}):
            suyas = [f for f in filas if f.canal == canal]
            abiertas.add_metric([canal], sum(f.abiertas for f in suyas))
            apartadas.add_metric([canal], sum(f.apartadas for f in suyas))
            antigua.add_metric([canal], max((f.mas_antigua_s for f in suyas), default=0.0))
            for fila in suyas:
                dinero.add_metric([canal, fila.moneda], fila.centavos)
        yield from (abiertas, apartadas, antigua, dinero)


__all__ = ["TIPO", "Medidas"]
