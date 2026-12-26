"""``python -m acuse.servicio api | despachador | migrar``: arma las piezas y arranca una."""
from __future__ import annotations

import logging
import os
import signal
import sys

import httpx2
import uvicorn
from sqlalchemy.orm import sessionmaker

from acuse.servicio import esquema
from acuse.servicio.ajustes import AjusteInvalido, Ajustes, url_de_sqlalchemy
from acuse.servicio.api import crear_app
from acuse.servicio.base import conectar
from acuse.servicio.despachador import Despachador, atender_salud
from acuse.servicio.envio import Mensajero
from acuse.servicio.medidas import Medidas

log = logging.getLogger("acuse")


def main(argumentos: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)      # si no, una línea por cada envío
    if argumentos not in (["api"], ["despachador"], ["migrar"]):
        print(__doc__, file=sys.stderr)
        return 2
    if argumentos == ["migrar"]:        # corre antes que todo lo demás: sólo necesita la base
        engine = conectar(url_de_sqlalchemy(os.environ["ACUSE_BD"]), consulta_ms=0)
        esquema.migrar(engine)
        log.info("esquema en la versión %s", esquema.actual(engine))
        return 0
    try:
        ajustes = Ajustes.desde_entorno(os.environ)
        if argumentos == ["api"]:
            ajustes.para_la_api()
    except (AjusteInvalido, OSError) as exc:
        log.error("no arranca: %s", exc)
        return 78        # EX_CONFIG: no se arregla reintentando
    engine = conectar(ajustes.bd)
    fabrica = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    if argumentos == ["api"]:
        app = crear_app(fabrica, ajustes, esquema_al_dia=lambda: esquema.al_dia(engine))
        # Al recibir SIGTERM deja de aceptar, termina lo que ya estaba atendiendo y sale.
        uvicorn.run(app, host="0.0.0.0", port=ajustes.puerto, access_log=False,  # dentro del pod
                    timeout_graceful_shutdown=20)
        return 0

    limites = httpx2.Limits(max_connections=ajustes.hilos, max_keepalive_connections=ajustes.hilos)
    with httpx2.Client(timeout=ajustes.espera_http_s, limits=limites) as cliente:
        despachador = Despachador(fabrica, ajustes, Mensajero(cliente, ajustes.rutas), Medidas())
        signal.signal(signal.SIGTERM, lambda *_: despachador.parar.set())
        signal.signal(signal.SIGINT, lambda *_: despachador.parar.set())
        servidor = atender_salud(despachador, ajustes.puerto)
        log.info("despachando «%s» como %s", ajustes.canal or "todos los canales", ajustes.quien)
        despachador.correr()
        servidor.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
