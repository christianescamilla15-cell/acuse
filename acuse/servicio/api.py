"""API del servicio: por aquí entran los trabajos y por aquí confirma cada receptor.

Un 202 significa una sola cosa: el trabajo y su pendiente YA están guardados. Cualquier otra respuesta —o ninguna— es
«no lo sé o no lo tomé», y repetir la petición con la misma clave siempre es seguro.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import DBAPIError, InterfaceError, InternalError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolAgotado
from sqlalchemy.orm import Session, sessionmaker
from starlette.exceptions import HTTPException

from acuse import __version__
from acuse.modelo import EstadoEntrega, ahora
from acuse.ruteo import SinRutaAplicable
from acuse.servicio import libro
from acuse.servicio.ajustes import OPERACION, Ajustes
from acuse.servicio.base import falta_la_base
from acuse.servicio.corte import CircuitoAbierto, Cortacircuitos
from acuse.servicio.firma import CLIENTE, ENCABEZADO, FirmaInvalida, de_peticion, verificar
from acuse.servicio.medidas import TIPO, Medidas
from acuse.servicio.mensajes import Acuse, Pedido, RespuestaAcuse

# Sin caracteres de control ni espacios en las orillas. PostgreSQL no puede guardar un NUL, y recortar en silencio haría
# que la referencia de aquí no fuera la del cliente.
LIMPIO = r"^[^\x00-\x20\x7f]([^\x00-\x1f\x7f]*[^\x00-\x20\x7f])?$"
Texto = Annotated[str, StringConstraints(pattern=LIMPIO, max_length=64)]
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$", description="El que devolvió `POST /v1/trabajos`.")]


def _mayor_que_cero(importe: str) -> str:
    if Decimal(importe) <= 0:
        raise ValueError("un pago de cero no es un pago")
    return importe


Importe = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,13}\.[0-9]{2}$"), AfterValidator(_mayor_que_cero)]


class TrabajoEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    referencia: Annotated[str, StringConstraints(pattern=LIMPIO, max_length=160)] = Field(
        description="Folio de negocio, tal como lo usa el cliente.", examples=["LIQ-000123"])
    importe: Importe = Field(
        description="Texto con dos decimales exactos y mayor que cero. El servicio no redondea dinero ajeno.",
        examples=["1520.75"])
    moneda: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = Field(examples=["MXN"])
    atributos: dict[Texto, Texto] = Field(
        default_factory=dict, max_length=10, description="Con esto se elige el canal.", examples=[{"destino": "NORTE"}])


class TrabajoSalida(BaseModel):
    entrega: str = Field(description="Con este id se consulta y con éste acusa el receptor.")
    estado: EstadoEntrega
    canal: str
    nueva: bool = Field(description="Falso si la clave ya se había aceptado con este mismo contenido.")


class AcuseEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entrega: Texto
    huella: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] = Field(
        description='SHA-256 de `["referencia","importe","moneda"]`, calculado sobre lo que el receptor GUARDÓ.')


class LoteAcuses(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receptor: Texto = Field(examples=["banco-norte"])
    acuses: list[AcuseEntrada] = Field(min_length=1, max_length=500)


class AcuseSalida(BaseModel):
    entrega: str
    respuesta: RespuestaAcuse


class EventoSalida(BaseModel):
    momento: datetime
    tipo: str
    actor: str | None
    detalle: str


class EntregaSalida(BaseModel):
    entrega: str
    referencia: str
    cliente: str | None = Field(
        description="Quién la pidió. Vacío si se aceptó antes de que los clientes se identificaran.")
    canal: str
    importe: str
    moneda: str
    estado: EstadoEntrega
    entregado: bool = Field(description="Sólo es verdadero cuando el receptor confirmó.")
    intentos: int
    aceptada_en: datetime
    enviada_en: datetime | None
    acusada_en: datetime | None
    acuse_por: str | None
    apartada: bool = Field(description="No se reintenta sola: espera a que una persona la reabra o la cierre.")
    detalle: str
    historia: list[EventoSalida]


class Reapertura(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: Texto = Field(description="Quién decide que se vuelva a intentar.")


class Cierre(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: Texto = Field(description="Quién decide que no se mande más.")
    motivo: Annotated[str, StringConstraints(pattern=LIMPIO, max_length=300)] = Field(
        description="Por qué, para quien la encuentre después.", examples=["La cuenta se canceló: va con otro folio"])


class Problema(BaseModel):
    error: str
    detalle: str


def _sesion(peticion: Request) -> Iterator[Session]:
    with peticion.app.state.sesion() as ses:
        yield ses


async def _firmado(
    peticion: Request, lote: LoteAcuses, firma: Annotated[str | None, Header(alias=ENCABEZADO)] = None,
) -> LoteAcuses:
    """El lote, sólo si lo firmó quien dice ser: la llave se elige por el nombre que viene adentro de lo firmado."""
    estado = peticion.app.state
    verificar(
        estado.llaves_acuses.get(lote.receptor, ()), await peticion.body(), firma, estado.reloj().timestamp())
    return lote


COMO_FIRMA_UN_CLIENTE = (
    '`t=<hora>,v1=<firma>`. La firma es el HMAC-SHA256, en hexadecimal, de '
    '`"<hora>.<método>\\n<ruta>\\n<Idempotency-Key>\\n<cuerpo>"`; lo que la petición no lleve va vacío.')


class NoIdentificado(Exception):
    """Quien pide no demostró quién es."""


class NoLeToca(Exception):
    """Se sabe quién es, y esto no lo puede hacer."""


async def _quien(
    peticion: Request,
    cliente: Annotated[str | None, Header(alias=CLIENTE, description="Quién pide.")] = None,
    firma: Annotated[str | None, Header(alias=ENCABEZADO, description=COMO_FIRMA_UN_CLIENTE)] = None,
) -> str:
    """El nombre de quien pide, sólo si la petición viene firmada con una de sus llaves."""
    estado = peticion.app.state
    contenido = de_peticion(
        peticion.method, peticion.url.path, peticion.headers.get("idempotency-key", ""), await peticion.body())
    try:
        verificar(estado.llaves_clientes.get(cliente, ()), contenido, firma, estado.reloj().timestamp())
    except FirmaInvalida as exc:
        raise NoIdentificado(str(exc)) from exc
    return cliente or ""


def _cliente(quien: Annotated[str, Depends(_quien)]) -> str:
    if quien == OPERACION:
        raise NoLeToca("Quien reabre y cierra pagos no puede pedirlos.")
    return quien


def _operacion(quien: Annotated[str, Depends(_quien)]) -> str:
    if quien != OPERACION:
        raise NoLeToca("Reabrir o cerrar una entrega le toca a operación.")
    return quien


# A nivel de módulo: FastAPI resuelve las anotaciones con los nombres del módulo, no con los de la función.
Sesion = Annotated[Session, Depends(_sesion)]
LoteFirmado = Annotated[LoteAcuses, Depends(_firmado)]
Quien = Annotated[str, Depends(_quien)]
Cliente = Annotated[str, Depends(_cliente)]


def _problema(codigo: int, error: str, detalle: str, **encabezados: str) -> JSONResponse:
    return JSONResponse({"error": error, "detalle": detalle}, codigo, headers=encabezados or None)


ERRORES: dict[int | str, dict] = {
    400: {"model": Problema, "description": "El cuerpo no es JSON legible."},
    401: {"model": Problema, "description": "La firma no es de quien dice ser."},
    422: {"model": Problema, "description": "La petición no se puede aceptar así. No se guardó nada."},
    503: {"model": Problema, "description": "No se sabe si quedó: repetir con la misma clave es seguro."},
}


NO_LE_TOCA: dict[int | str, dict] = {403: {"model": Problema, "description": "Se sabe quién es, y esto no le toca."}}


def crear_app(
    fabrica: sessionmaker, ajustes: Ajustes, *,
    reloj: Callable[[], datetime] = ahora, esquema_al_dia: Callable[[], bool] = lambda: True,
    corte: Cortacircuitos | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Acuse · servicio", version=__version__,
        description="Acepta liquidaciones, las manda a su receptor y no las da por entregadas hasta que él confirma.",
    )
    medidas = app.state.medidas = Medidas()
    corte = corte or Cortacircuitos()

    @contextmanager
    def sesion() -> Iterator[Session]:
        paso = corte.pasar()
        try:
            with fabrica() as ses:
                yield ses
        except (DBAPIError, PoolAgotado) as exc:
            (corte.fallo if falta_la_base(exc) else corte.sirvio)(paso)
            raise
        corte.sirvio(paso)

    app.state.sesion = sesion
    app.state.llaves_acuses, app.state.llaves_clientes = ajustes.llaves_acuses, ajustes.llaves_clientes
    app.state.reloj = reloj

    def leer_pendientes() -> list[libro.Pendiente]:
        with sesion() as ses:
            return libro.pendientes(ses, reloj())

    medidas.vigilar(ajustes.rutas.canales, leer_pendientes)

    @app.middleware("http")
    async def medir(peticion: Request, siguiente):
        inicio, codigo = time.perf_counter(), 500
        try:
            respuesta = await siguiente(peticion)
            codigo = respuesta.status_code
            return respuesta
        finally:
            # La plantilla y no la dirección: con el id adentro habría una serie por entrega.
            ruta = getattr(peticion.scope.get("route"), "path", "otra")
            medidas.http.labels(peticion.method, ruta, str(codigo)).observe(time.perf_counter() - inicio)

    # ---------------------------------------------------------------------------------------------------- errores

    @app.exception_handler(RequestValidationError)
    async def peticion_invalida(_: Request, exc: RequestValidationError) -> JSONResponse:
        medidas.trabajos.labels("peticion_invalida").inc()
        motivos = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])
        return _problema(422, "peticion_invalida", motivos)

    @app.exception_handler(HTTPException)
    async def error_http(_: Request, exc: HTTPException) -> JSONResponse:
        """Los que decide el marco (cuerpo ilegible, ruta o método que no existen), con la misma forma que los demás."""
        nombre = {400: "cuerpo_ilegible", 404: "no_existe", 405: "metodo_no_permitido"}.get(exc.status_code, "error")
        return _problema(exc.status_code, nombre, str(exc.detail), **(exc.headers or {}))

    @app.exception_handler(SinRutaAplicable)
    async def sin_ruta(_: Request, exc: SinRutaAplicable) -> JSONResponse:
        medidas.trabajos.labels("sin_ruta").inc()
        return _problema(422, "sin_ruta", str(exc))

    @app.exception_handler(libro.ClaveReusada)
    async def clave_reusada(_: Request, exc: libro.ClaveReusada) -> JSONResponse:
        medidas.trabajos.labels("clave_reusada").inc()
        return _problema(422, "clave_reusada", str(exc))

    @app.exception_handler(FirmaInvalida)
    async def firma_invalida(_: Request, exc: FirmaInvalida) -> JSONResponse:
        medidas.acuses.labels("firma_invalida").inc()
        return _problema(401, "firma_invalida", str(exc))

    @app.exception_handler(NoIdentificado)
    async def no_identificado(_: Request, exc: NoIdentificado) -> JSONResponse:
        return _problema(401, "no_identificado", str(exc))

    @app.exception_handler(NoLeToca)
    async def no_le_toca(_: Request, exc: NoLeToca) -> JSONResponse:
        return _problema(403, "no_le_toca", str(exc))

    async def base_no_disponible(_: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, DBAPIError) and not isinstance(exc, (OperationalError, InterfaceError, InternalError)):
            raise exc        # eso no se arregla esperando: es un defecto y debe verse como 500
        return _problema(503, "base_no_disponible", "Repite la petición con la misma clave.", **{"Retry-After": "1"})

    for sin_base in (DBAPIError, PoolAgotado, CircuitoAbierto):
        app.add_exception_handler(sin_base, base_no_disponible)

    # -------------------------------------------------------------------------------------------------- operación

    @app.post(
        "/v1/trabajos", status_code=202, tags=["trabajos"], summary="Aceptar un trabajo",
        response_description="Aceptado: ya está guardado y alguien lo va a mandar.",
        responses={
            200: {"model": TrabajoSalida, "description": "Ya se había aceptado; es la misma entrega."},
            **ERRORES, **NO_LE_TOCA},
    )
    def aceptar(
        cliente: Cliente, cuerpo: TrabajoEntrada, respuesta: Response, ses: Sesion,
        clave: Annotated[str, Header(
            alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{8,64}$",
            description="La elige el cliente, una por trabajo. Repetirla con el mismo contenido no duplica nada.")],
    ) -> TrabajoSalida:
        """Guarda el trabajo y lo que falta por hacer con él en una sola transacción, y sólo entonces contesta."""
        pedido = Pedido(
            clave, cuerpo.referencia, Decimal(cuerpo.importe), cuerpo.moneda, dict(cuerpo.atributos), cliente)
        aceptacion = libro.aceptar(ses, pedido, ajustes.rutas, reloj())
        medidas.trabajos.labels("aceptado" if aceptacion.nueva else "repetido").inc()
        if aceptacion.nueva:
            medidas.aceptados.labels(aceptacion.canal).inc()
        else:
            respuesta.status_code = 200
        return TrabajoSalida(
            entrega=aceptacion.entrega_id, estado=aceptacion.estado, canal=aceptacion.canal, nueva=aceptacion.nueva)

    @app.post(
        "/v1/acuses", tags=["acuses"], summary="Confirmar lo recibido",
        response_description="Qué pasó con cada acuse, en el orden en que llegaron.",
        responses=ERRORES,
    )
    def acusar(lote: LoteFirmado, ses: Sesion) -> list[AcuseSalida]:
        """Sólo el receptor al que se le mandó cierra una entrega, y sólo si lo que guardó es lo que se le mandó."""
        respuestas = libro.acusar(ses, lote.receptor, [Acuse(a.entrega, a.huella) for a in lote.acuses], reloj())
        for _, respuesta, segundos in respuestas:
            medidas.acuses.labels(respuesta.value).inc()
            if segundos is not None:
                medidas.confirmacion.labels(lote.receptor).observe(segundos)
        return [AcuseSalida(entrega=a.entrega_id, respuesta=r) for a, r, _ in respuestas]

    @app.get(
        "/v1/entregas/{entrega}", tags=["entregas"], summary="Consultar una entrega y su historia",
        response_description="Dónde va y todo lo que le ha pasado.",
        responses={404: {"model": Problema, "description": "No existe, o la pidió otro cliente."},
                   401: ERRORES[401], 422: ERRORES[422], 503: ERRORES[503]},
    )
    def consultar(quien: Quien, entrega: Id, ses: Sesion) -> EntregaSalida:
        """El estado de hoy y la secuencia completa: con eso se explica cualquier entrega sin abrir la base.

        Cada cliente ve sólo las suyas, y operación, todas.
        """
        hallada = libro.consultar(ses, entrega)
        if hallada is None or quien not in (OPERACION, hallada[1].cliente):
            return _problema(404, "no_existe", f"No hay una entrega «{entrega}».")        # type: ignore[return-value]
        fila, salida, eventos = hallada
        return EntregaSalida(
            entrega=fila.id, referencia=fila.referencia, cliente=salida.cliente, canal=salida.canal,
            importe=f"{salida.centavos // 100}.{salida.centavos % 100:02d}", moneda=salida.moneda,
            estado=fila.estado, entregado=fila.entregado, intentos=fila.intentos,
            aceptada_en=salida.aceptada_en, enviada_en=fila.enviado_en, acusada_en=fila.acusado_en,
            acuse_por=fila.acuse_por, apartada=salida.abierta and salida.proximo_intento is None, detalle=fila.detalle,
            historia=[EventoSalida(momento=e.momento, tipo=e.tipo, actor=e.actor, detalle=e.detalle) for e in eventos],
        )

    @app.post(
        "/v1/entregas/{entrega}/reintento", status_code=202, tags=["entregas"], summary="Reabrir una entrega apartada",
        response_description="Se va a volver a intentar.", dependencies=[Depends(_operacion)],
        responses={409: {"model": Problema, "description": "No está apartada: no hay nada que reabrir."},
                   **ERRORES, **NO_LE_TOCA},
    )
    def reabrir(entrega: Id, cuerpo: Reapertura, ses: Sesion) -> dict[str, str]:
        """Lo que el receptor rechazó en definitiva no se reintenta solo. Alguien lo revisa y lo reabre aquí."""
        if not libro.reabrir(ses, entrega, cuerpo.actor, reloj()):
            return _problema(409, "no_apartada", "Esa entrega no está apartada.")         # type: ignore[return-value]
        return {"entrega": entrega}

    @app.post(
        "/v1/entregas/{entrega}/cierre", tags=["entregas"], summary="Cerrar una entrega apartada sin entregarla",
        response_description="No se va a volver a mandar.", dependencies=[Depends(_operacion)],
        responses={409: {"model": Problema, "description": "No está apartada: no hay nada que cerrar."},
                   **ERRORES, **NO_LE_TOCA},
    )
    def cerrar(entrega: Id, cuerpo: Cierre, ses: Sesion) -> dict[str, str]:
        """Para lo que ya no se debe mandar. No cuenta como entregada: queda fallida, con quién la cerró y por qué."""
        if not libro.cerrar(ses, entrega, cuerpo.actor, cuerpo.motivo, reloj()):
            return _problema(409, "no_apartada", "Esa entrega no está apartada.")         # type: ignore[return-value]
        return {"entrega": entrega}

    # -------------------------------------------------------------------------------------------------- operarlo

    lista_una_vez = {"si": False}

    @app.get("/salud", include_in_schema=False)
    async def salud() -> dict[str, str]:
        """¿El proceso responde? No pregunta por la base: reiniciar este pod no la va a levantar."""
        return {"proceso": "responde"}

    @app.get("/lista", include_in_schema=False)
    def lista() -> JSONResponse:
        """¿Ya puede recibir tráfico? Una vez que pudo, la caída de la base no lo saca de servicio.

        Si lo sacara, la base que comparten todas las réplicas las sacaría a todas a la vez, y el cliente vería una
        conexión rechazada en vez de un 503 que le dice qué hacer.
        """
        if not lista_una_vez["si"]:
            try:
                lista_una_vez["si"] = esquema_al_dia()
            except DBAPIError:
                pass        # sin base todavía no está lista; la sonda vuelve a preguntar
        si = lista_una_vez["si"]
        return JSONResponse({"lista": si}, 200 if si else 503)

    @app.get("/metrics", include_in_schema=False)
    def metricas() -> Response:
        return Response(medidas.texto(), media_type=TIPO)

    return app


__all__ = ["crear_app"]
