"""El libro de entregas: cada paso es una transacción corta que deja la base en un estado del que se puede seguir.

Entre un paso y el siguiente el proceso se puede morir. Lo que lo hace seguro no es evitar la muerte sino que, en
cualquier punto, lo que quedó escrito basta para que otro proceso continúe:

    aceptar   entrega + salida, juntas. Si no hay commit, el cliente no recibió un «aceptado».
    tomar     la salida se aparta por un rato (arriendo). Si quien la tomó muere, el rato se acaba y otro la toma.
    asentar   sólo escribe quien conserva el arriendo. Un proceso que despierta tarde no pisa lo que hizo el otro.
    acusar    sólo el receptor, y sólo si la huella de lo que guardó es la de lo que se mandó.

**Orden de candados.** Quien cambia una entrega toma antes su fila de ``salidas``; si son varias, por orden de id. Con
un solo orden para todos, un acuse y un despacho no se pueden quedar esperando el uno al otro.
"""
from __future__ import annotations

import hmac
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from acuse.estados import Evento, siguiente
from acuse.modelo import EstadoEntrega
from acuse.persistencia import EntregaORM, EventoORM
from acuse.servicio.ajustes import Rutas
from acuse.servicio.mensajes import Acuse, Desenlace, Envio, Pedido, RespuestaAcuse, Resultado
from acuse.servicio.tablas import SalidaORM

ALARGUES_DE_PLAZO = 3    # el plazo del acuse se duplica en cada reenvío, hasta 2^3 = 8 veces


class ClaveReusada(ValueError):
    """La misma clave con otro contenido: son dos trabajos distintos y el cliente cree que es uno."""


@dataclass(frozen=True)
class Aceptacion:
    entrega_id: str
    estado: EstadoEntrega
    canal: str
    nueva: bool


@dataclass(frozen=True)
class Asiento:
    asentadas: int
    perdidas: int       # resultados descartados: el arriendo ya era de otro


@dataclass(frozen=True)
class Pendiente:
    """Lo aceptado y sin confirmar de un canal: cuánto, desde cuándo y por cuánto dinero."""

    canal: str
    moneda: str
    abiertas: int
    apartadas: int
    centavos: int
    mas_antigua_s: float


# ------------------------------------------------------------------------------------------------------- aceptar


def aceptar(ses: Session, pedido: Pedido, rutas: Rutas, momento: datetime) -> Aceptacion:
    """Guarda el trabajo y su pendiente en una sola transacción. Volver a pedir lo mismo no lo duplica."""
    repetida = _ya_aceptada(ses, pedido)
    if repetida is not None:
        return repetida
    canal = rutas.resolver(pedido.referencia, pedido.atributos)      # SinRutaAplicable: no se guarda nada
    entrega = EntregaORM(
        id=uuid.uuid4().hex, trabajo_id=pedido.clave, referencia=pedido.referencia, canal=canal.nombre,
        estado=EstadoEntrega.PENDIENTE, intentos=0, plazo_acuse_s=canal.plazo_acuse_s,
        detalle="Aceptada; falta mandarla.", idempotencia=pedido.clave, creado_en=momento,
    )
    try:
        ses.add(entrega)
        ses.flush()      # si otro está aceptando la misma clave en este instante, aquí se espera a ver qué hizo
        ses.add(SalidaORM(
            entrega_id=entrega.id, canal=canal.nombre, carga=pedido.carga, huella=pedido.huella,
            centavos=pedido.centavos, moneda=pedido.moneda, aceptada_en=momento, abierta=True, proximo_intento=momento,
        ))
        _anotar(ses, entrega.id, "aceptado", f"Va por «{canal.nombre}».", momento)
        ses.commit()
    except IntegrityError:
        ses.rollback()
        repetida = _ya_aceptada(ses, pedido)
        if repetida is None:
            raise
        return repetida
    return Aceptacion(entrega.id, entrega.estado, canal.nombre, nueva=True)


def _ya_aceptada(ses: Session, pedido: Pedido) -> Aceptacion | None:
    fila = ses.execute(
        select(EntregaORM, SalidaORM.carga)
        .join(SalidaORM, SalidaORM.entrega_id == EntregaORM.id)
        .where(EntregaORM.idempotencia == pedido.clave)
    ).one_or_none()
    if fila is None:
        return None
    entrega, carga = fila
    if carga != pedido.carga:
        raise ClaveReusada(
            f"La clave «{pedido.clave}» ya se usó para «{entrega.referencia}» con otro contenido. No se cambió nada: "
            "un trabajo distinto necesita su propia clave."
        )
    return Aceptacion(entrega.id, entrega.estado, entrega.canal or "", nueva=False)


# ----------------------------------------------------------------------------------------------- tomar y asentar


def tomar(
    ses: Session, *, canal: str | None, quien: str, lote: int, arriendo_s: float, momento: datetime,
) -> tuple[str, list[Envio]]:
    """Aparta hasta ``lote`` entregas para mandarlas. Nadie más las ve hasta que venza el arriendo.

    La misma consulta trae lo nuevo, lo que falló y le vuelve a tocar, y lo ENVIADO cuyo plazo venció sin acuse.
    """
    arriendo = f"{quien[:80]}:{uuid.uuid4().hex}"
    consulta = select(SalidaORM).where(SalidaORM.abierta, SalidaORM.proximo_intento < momento)
    if canal is not None:
        consulta = consulta.where(SalidaORM.canal == canal)
    salidas = list(ses.scalars(
        consulta.order_by(SalidaORM.proximo_intento).limit(lote).with_for_update(skip_locked=True)
    ))
    if not salidas:
        ses.rollback()
        return arriendo, []

    # Aparte y después del candado: así se lee lo último confirmado y no la foto de antes de esperar.
    entregas = _entregas(ses, salidas)
    envios = []
    for salida in salidas:
        entrega = entregas[salida.entrega_id]
        if entrega.estado is EstadoEntrega.ENVIADO:
            entrega.estado = siguiente(entrega.estado, Evento.VENCIMIENTO)
            entrega.detalle = f"Pasaron {entrega.plazo_acuse_s} s sin acuse: se vuelve a mandar."
            _anotar(ses, entrega.id, "sin_acuse", entrega.detalle, momento)
        salida.arriendo = arriendo
        salida.proximo_intento = momento + timedelta(seconds=arriendo_s)
        envios.append(Envio(entrega.id, salida.canal, salida.carga.encode("utf-8"), entrega.intentos + 1))
    ses.commit()
    return arriendo, envios


def asentar(
    ses: Session, arriendo: str, resultados: Mapping[str, Resultado], *,
    rutas: Rutas, retroceso: Callable[[int], float],
) -> Asiento:
    """Escribe qué pasó con cada envío, sólo de los que siguen siendo de este arriendo."""
    salidas = list(ses.scalars(
        select(SalidaORM)
        .where(SalidaORM.entrega_id.in_(resultados), SalidaORM.arriendo == arriendo)
        .order_by(SalidaORM.entrega_id)
        .with_for_update()
    ))
    entregas = _entregas(ses, salidas)
    for salida in salidas:
        entrega, resultado = entregas[salida.entrega_id], resultados[salida.entrega_id]
        entrega.intentos += 1
        salida.arriendo = None
        if resultado.desenlace is Desenlace.DEPOSITADO:
            entrega.estado = siguiente(entrega.estado, Evento.DEPOSITO)
            entrega.enviado_en = resultado.momento
            # Un receptor lento no se arregla mandándole lo mismo más seguido: cada reenvío espera el doble.
            base = rutas.canales[salida.canal].plazo_acuse_s
            entrega.plazo_acuse_s = base * 2 ** min(entrega.intentos - 1, ALARGUES_DE_PLAZO)
            entrega.detalle = "El receptor contestó que sí. Todavía no es una entrega: falta su acuse."
            salida.proximo_intento = resultado.momento + timedelta(seconds=entrega.plazo_acuse_s)
            _anotar(ses, entrega.id, "enviado", f"Intento {entrega.intentos}.", resultado.momento)
        else:
            entrega.estado = siguiente(entrega.estado, Evento.FALLA_CANAL)
            entrega.detalle = resultado.detalle[:500]
            definitivo = resultado.desenlace is Desenlace.RECHAZO
            salida.proximo_intento = (
                None if definitivo else resultado.momento + timedelta(seconds=retroceso(entrega.intentos))
            )
            _anotar(ses, entrega.id, "apartado" if definitivo else "fallido",
                    f"Intento {entrega.intentos}: {entrega.detalle}", resultado.momento)
    ses.commit()
    return Asiento(len(salidas), len(resultados) - len(salidas))


# -------------------------------------------------------------------------------------------------------- acusar


def acusar(
    ses: Session, receptor: str, acuses: Iterable[Acuse], momento: datetime,
) -> list[tuple[Acuse, RespuestaAcuse, float | None]]:
    """Registra lo que el receptor dice haber GUARDADO. Devuelve qué pasó con cada uno, en el mismo orden.

    El tercer valor son los segundos desde que se aceptó hasta el acuse, sólo para los que se acusaron ahora.
    """
    acuses = list(acuses)
    salidas = {
        s.entrega_id: s
        for s in ses.scalars(
            select(SalidaORM).where(SalidaORM.entrega_id.in_({a.entrega_id for a in acuses}))
            .order_by(SalidaORM.entrega_id).with_for_update()
        )
    }
    entregas = _entregas(ses, salidas.values())
    respuestas: list[tuple[Acuse, RespuestaAcuse, float | None]] = []
    for acuse in acuses:
        salida = salidas.get(acuse.entrega_id)
        if salida is None:
            _anotar(ses, None, "acuse_sin_entrega",
                    f"Acusó la entrega «{acuse.entrega_id[:64]}», que nadie le mandó.", momento, receptor)
            respuestas.append((acuse, RespuestaAcuse.DESCONOCIDA, None))
            continue
        entrega, segundos = entregas[salida.entrega_id], None
        if not hmac.compare_digest(acuse.huella, salida.huella):
            respuesta = RespuestaAcuse.HUELLA_DISTINTA
            _anotar(ses, entrega.id, "acuse_huella_distinta",
                    "Lo que guardó no es lo que se le mandó: no cuenta como entrega.", momento, receptor)
        elif entrega.estado is EstadoEntrega.ACUSADO:
            respuesta = RespuestaAcuse.YA_ACUSADA
        elif entrega.estado is EstadoEntrega.ENVIADO:
            respuesta = RespuestaAcuse.ACUSADA
            entrega.estado = siguiente(entrega.estado, Evento.ACUSE_RECEPTOR)
            entrega.acusado_en, entrega.acuse_por = momento, receptor
            entrega.detalle = f"«{receptor}» confirmó lo que guardó."
            salida.abierta, salida.proximo_intento, salida.arriendo = False, None, None
            segundos = (momento - salida.aceptada_en).total_seconds()
            _anotar(ses, entrega.id, "acusado", entrega.detalle, momento, receptor)
        elif entrega.estado is EstadoEntrega.SIN_ACUSE:
            respuesta = RespuestaAcuse.TARDIA
            _anotar(ses, entrega.id, "acuse_tardio",
                    "Llegó con el plazo vencido; el reenvío la cierra.", momento, receptor)
        else:
            respuesta = RespuestaAcuse.AUN_NO_ENVIADA
        respuestas.append((acuse, respuesta, segundos))
    ses.commit()
    return respuestas


def reabrir(ses: Session, entrega_id: str, actor: str, momento: datetime) -> bool:
    """Una persona decide que una entrega apartada se vuelva a intentar. Queda escrito quién fue."""
    salida = ses.scalar(select(SalidaORM).where(SalidaORM.entrega_id == entrega_id).with_for_update())
    if salida is None or not salida.abierta or salida.proximo_intento is not None:
        ses.rollback()
        return False
    salida.proximo_intento = momento
    _anotar(ses, entrega_id, "reabierto", "Se vuelve a intentar por decisión de una persona.", momento, actor)
    ses.commit()
    return True


# ----------------------------------------------------------------------------------------------------- consultar


def pendientes(ses: Session, momento: datetime) -> list[Pendiente]:
    """Lo aceptado que nadie ha confirmado, por canal y moneda. Sólo recorre el índice de lo abierto."""
    filas = ses.execute(
        select(
            SalidaORM.canal, SalidaORM.moneda, func.count(),
            func.sum(case((SalidaORM.proximo_intento.is_(None), 1), else_=0)),
            func.sum(SalidaORM.centavos), func.min(SalidaORM.aceptada_en),
        ).where(SalidaORM.abierta).group_by(SalidaORM.canal, SalidaORM.moneda)
    ).all()
    return [
        Pendiente(canal, moneda, cuantas, int(apartadas), int(centavos), (momento - desde).total_seconds())
        for canal, moneda, cuantas, apartadas, centavos, desde in filas
    ]


def consultar(ses: Session, entrega_id: str) -> tuple[EntregaORM, SalidaORM, list[EventoORM]] | None:
    fila = ses.execute(
        select(EntregaORM, SalidaORM).join(SalidaORM, SalidaORM.entrega_id == EntregaORM.id)
        .where(EntregaORM.id == entrega_id)
    ).one_or_none()
    if fila is None:
        return None
    eventos = list(ses.scalars(select(EventoORM).where(EventoORM.entrega_id == entrega_id).order_by(EventoORM.id)))
    return fila[0], fila[1], eventos


def _entregas(ses: Session, salidas: Iterable[SalidaORM]) -> dict[str, EntregaORM]:
    ids = [s.entrega_id for s in salidas]
    return {e.id: e for e in ses.scalars(select(EntregaORM).where(EntregaORM.id.in_(ids)))} if ids else {}


def _anotar(
    ses: Session, entrega_id: str | None, tipo: str, detalle: str, momento: datetime, actor: str | None = None,
) -> None:
    ses.add(EventoORM(entrega_id=entrega_id, momento=momento, tipo=tipo, actor=actor, detalle=detalle))


__all__ = [
    "Aceptacion", "Asiento", "ClaveReusada", "Pendiente",
    "aceptar", "acusar", "asentar", "consultar", "pendientes", "reabrir", "tomar",
]
