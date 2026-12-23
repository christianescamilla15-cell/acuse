"""Un banco simulado con el defecto de muchos de verdad: contesta «recibido» y guarda DESPUÉS.

    python -m laboratorio.banco

Lo que le llega entra a un buzón en memoria y contesta 202. Otro hilo lo pasa a su base, y otro avisa a Acuse de lo que
quedó guardado. Si el proceso muere con cosas en el buzón, esos 202 fueron mentira: es justo el caso que un emisor que
se conforma con «me contestó que sí» pierde sin enterarse.

Lo que sí hace bien es reconocer la clave de cada entrega: la misma, dos veces, es un solo abono.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import re
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx2
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, String, case, create_engine, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

log = logging.getLogger("banco")
IMPORTE = re.compile(r"^(\d{1,13})\.(\d{2})$")
# Con cualquiera de estas respuestas ya no hay nada que repetir. Sólo «aun_no_enviada» pide volver a avisar.
FINALES = {"acusada", "ya_acusada", "tardia", "huella_distinta", "desconocida"}
APARTADO_S = 5      # más de lo que dura un aviso


class Base(DeclarativeBase):
    pass


class Recibido(Base):
    """Un abono. La llave primaria es la clave de la entrega: la base misma impide abonar dos veces."""

    __tablename__ = "recibidos"
    __table_args__ = (
        Index("ix_recibidos_por_avisar", "proximo_aviso",
              postgresql_where=text("falta_avisar"), sqlite_where=text("falta_avisar")),
    )

    clave: Mapped[str] = mapped_column(String(64), primary_key=True)
    referencia: Mapped[str] = mapped_column(String(160))
    centavos: Mapped[int] = mapped_column(BigInteger)
    moneda: Mapped[str] = mapped_column(String(3))
    # El intento más temprano que quedó guardado, no el que llegó primero a la base: con dos réplicas, la segunda copia
    # puede guardarse antes que la primera. Si aquí dice más de 1, la primera se perdió de verdad.
    primer_intento: Mapped[int] = mapped_column(Integer)
    veces: Mapped[int] = mapped_column(Integer)               # cuántas veces llegó; se abonó una
    conflictos: Mapped[int] = mapped_column(Integer)          # cuántas llegó la misma clave con OTRO contenido
    recibida_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    falta_avisar: Mapped[bool] = mapped_column(Boolean)
    proximo_aviso: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def huella(referencia: str, centavos: int, moneda: str) -> str:
    """El contrato, escrito otra vez y por separado: si las dos versiones difieren, ningún acuse pasa."""
    importe = f"{centavos // 100}.{centavos % 100:02d}"
    canonico = json.dumps([referencia, importe, moneda], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonico.encode()).hexdigest()


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


class Banco:
    def __init__(
        self, nombre: str, engine: Engine, cliente: httpx2.Client, url_acuses: str, llave: bytes,
        reloj: Callable[[], datetime] = _ahora,
    ) -> None:
        self.nombre, self.cliente, self.url_acuses, self.llave = nombre, cliente, url_acuses, llave
        self.reloj = reloj
        self.fabrica = sessionmaker(bind=engine, expire_on_commit=False)
        self._insertar = (postgresql if engine.dialect.name == "postgresql" else sqlite).insert
        self.buzon: queue.Queue[dict] = queue.Queue()

    def recibir(self, clave: str, intento: int, cuerpo: object) -> str | None:
        """Al buzón, y ya. Devuelve el motivo si así nunca lo aceptaría."""
        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("importe"), str):
            return "falta el importe como texto"
        partes = IMPORTE.match(cuerpo["importe"])
        if partes is None or not clave or not cuerpo.get("referencia") or not cuerpo.get("moneda"):
            return "faltan datos o el importe no trae dos decimales"
        self.buzon.put({
            "clave": clave, "referencia": cuerpo["referencia"], "moneda": cuerpo["moneda"],
            "centavos": int(partes[1]) * 100 + int(partes[2]), "primer_intento": intento,
        })
        return None

    def guardar(self, maximo: int = 100) -> int:
        """Pasa lo del buzón a la base, en una transacción. Si la base no está, se queda esperando con lo mismo."""
        lote: list[dict] = []
        while len(lote) < maximo and not self.buzon.empty():
            lote.append(self.buzon.get())
        if not lote:
            return 0
        lote.sort(key=lambda fila: fila["clave"])      # mismo orden en todas las réplicas: no se bloquean entre sí
        while True:
            try:
                with self.fabrica.begin() as ses:
                    for fila in lote:
                        ses.execute(self._abonar(fila, self.reloj()))
                return len(lote)
            except DBAPIError as exc:
                log.warning("la base del banco no respondió: %s", type(exc.orig).__name__)
                time.sleep(0.5)

    def _abonar(self, fila: dict, momento: datetime):
        nueva = self._insertar(Recibido).values(
            **fila, veces=1, conflictos=0, recibida_en=momento, falta_avisar=True, proximo_aviso=momento)
        igual = (
            (Recibido.referencia == nueva.excluded.referencia)
            & (Recibido.centavos == nueva.excluded.centavos)
            & (Recibido.moneda == nueva.excluded.moneda)
        )
        return nueva.on_conflict_do_update(index_elements=["clave"], set_={
            "veces": Recibido.veces + 1,
            "conflictos": Recibido.conflictos + case((igual, 0), else_=1),
            "primer_intento": case(
                (nueva.excluded.primer_intento < Recibido.primer_intento, nueva.excluded.primer_intento),
                else_=Recibido.primer_intento),
            "falta_avisar": True,           # volvió a llegar: del otro lado no saben que ya lo tengo
            "proximo_aviso": nueva.excluded.proximo_aviso,
        })

    def avisar(self, maximo: int = 200) -> int:
        """Confirma a Acuse lo que YA está en la base, con la huella calculada de lo guardado.

        Lo aparta, suelta la base y sólo entonces sale a la red: si Acuse tarda, aquí nadie espera por un candado.
        """
        with self.fabrica.begin() as ses:
            ahora = self.reloj()
            filas = list(ses.scalars(
                select(Recibido).where(Recibido.falta_avisar, Recibido.proximo_aviso < ahora)
                .order_by(Recibido.proximo_aviso).limit(maximo).with_for_update(skip_locked=True)
            ))
            for fila in filas:
                fila.proximo_aviso = ahora + timedelta(seconds=APARTADO_S)      # si aquí me muero, lo avisa otro
        if not filas:
            return 0
        cuerpo = json.dumps({"receptor": self.nombre, "acuses": [
            {"entrega": f.clave, "huella": huella(f.referencia, f.centavos, f.moneda)} for f in filas
        ]}).encode()
        try:
            respuesta = self.cliente.post(self.url_acuses, content=cuerpo, headers={
                "Content-Type": "application/json", "Acuse-Firma": self._firmar(cuerpo)})
            respuestas = respuesta.json() if respuesta.status_code == 200 else []
        except (httpx2.HTTPError, ValueError):
            respuestas = []
        finales = {r["entrega"] for r in respuestas if r["respuesta"] in FINALES}
        avisadas = {f.clave: f.veces for f in filas}
        with self.fabrica.begin() as ses:
            for fila in ses.scalars(        # en el orden de `guardar`, para no bloquearse entre sí
                select(Recibido).where(Recibido.clave.in_(avisadas)).order_by(Recibido.clave).with_for_update()
            ):
                if fila.veces != avisadas[fila.clave]:
                    continue                # mientras avisaba llegó otra copia, y ésa también espera su confirmación
                if fila.clave in finales:
                    fila.falta_avisar = False
                else:
                    fila.proximo_aviso = ahora + timedelta(seconds=1)
        return len(finales)

    def _firmar(self, cuerpo: bytes) -> str:
        t = int(self.reloj().timestamp())
        return f"t={t},v1={hmac.new(self.llave, f'{t}.'.encode() + cuerpo, hashlib.sha256).hexdigest()}"


def crear_app(banco: Banco, demora_s: float) -> FastAPI:
    def repetir(paso, pausa: float) -> None:
        while True:
            try:
                hizo = paso()
            except DBAPIError as exc:
                log.warning("la base del banco no respondió: %s", type(exc.orig).__name__)
                hizo = 0
            if not hizo:
                time.sleep(pausa)

    def guardar_con_calma() -> int:
        time.sleep(demora_s)          # lo que tarda un banco en «procesar»: mientras, todo sigue sólo en memoria
        return banco.guardar(1000)

    @asynccontextmanager
    async def vida(_: FastAPI):
        threading.Thread(target=repetir, args=(guardar_con_calma, 0.05), daemon=True).start()
        threading.Thread(target=repetir, args=(banco.avisar, 0.2), daemon=True).start()
        yield

    app = FastAPI(title=f"Banco simulado · {banco.nombre}", lifespan=vida)

    @app.post("/v1/liquidaciones")
    async def liquidacion(peticion: Request) -> Response:
        try:
            cuerpo = json.loads(await peticion.body())
        except ValueError:
            cuerpo = None
        intento = peticion.headers.get("acuse-intento", "1")
        motivo = banco.recibir(
            peticion.headers.get("idempotency-key", ""), int(intento) if intento.isdigit() else 1, cuerpo)
        return JSONResponse({"motivo": motivo}, 422) if motivo else Response(status_code=202)

    @app.get("/salud")
    async def salud() -> dict[str, int]:
        return {"en_buzon": banco.buzon.qsize()}

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    engine = create_engine(os.environ["BANCO_BD"].replace("postgresql://", "postgresql+psycopg://", 1),
                           pool_pre_ping=True, connect_args={"connect_timeout": 3})
    while True:
        try:
            Base.metadata.create_all(engine)
            break
        except DBAPIError as exc:
            log.info("la base del banco todavía no contesta: %s", type(exc.orig).__name__)
            time.sleep(2)
    # Una conexión por aviso: así una regla de red que cambia le aplica al siguiente, no cuando se cierre la conexión.
    cliente = httpx2.Client(timeout=3, limits=httpx2.Limits(max_keepalive_connections=0))
    banco = Banco(os.environ["BANCO_NOMBRE"], engine, cliente,
                  os.environ["BANCO_ACUSES_URL"], os.environ["BANCO_LLAVE"].encode())
    uvicorn.run(crear_app(banco, float(os.environ.get("BANCO_DEMORA_S", "0.5"))), host="0.0.0.0",
                port=int(os.environ.get("BANCO_PUERTO", "8000")), access_log=False)


if __name__ == "__main__":
    main()
