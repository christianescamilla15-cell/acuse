"""El cuadre: tres cuentas llevadas por separado que tienen que dar lo mismo, al centavo.

    python -m laboratorio.cuadre evidencia/          # cliente.csv · acuse.csv · banco-*.csv

    el cliente    lo que le contestaron «aceptado»       (lo anotó laboratorio.carga)
    Acuse         lo que dice su base                    (exportada con psql, no con el código del servicio)
    cada banco    lo que quedó abonado en la suya        (igual)

Sólo biblioteca estándar y sólo centavos enteros. Y se prueba a sí mismo: con ``--control-negativo`` descompone una
copia de las cuentas, una vez por cada cosa que revisa, y exige que salga a la luz. Un cuadre que nunca falla no mira
nada.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

A_TIEMPO_S = 30
# A qué banco debía llegar lo que pidió el cliente. Se escribe aquí en vez de preguntárselo a Acuse: si un día lo manda
# al banco que no es, sus propias cuentas dirían que todo está en orden.
DESTINOS = {"NORTE": "banco-norte", "SUR": "banco-sur"}
Fila = dict[str, str]


@dataclass
class Cuentas:
    cliente: list[Fila]
    acuse: list[Fila]
    bancos: dict[str, list[Fila]]          # nombre del canal → sus abonos


@dataclass
class Informe:
    hallazgos: list[tuple[str, str]] = field(default_factory=list)
    cifras: dict = field(default_factory=dict)

    def anotar(self, tipo: str, detalle: str) -> None:
        self.hallazgos.append((tipo, detalle))

    @property
    def cuadra(self) -> bool:
        return not self.hallazgos


def _contenido(fila: Fila) -> tuple[str, int, str]:
    return fila["referencia"], int(fila["centavos"]), fila["moneda"]


def cuadrar(cuentas: Cuentas) -> Informe:
    informe = Informe()
    confirmados = [f for f in cuentas.cliente if f["entrega"]]
    sin_respuesta = {f["clave"] for f in cuentas.cliente if not f["entrega"]}
    if not confirmados or not cuentas.acuse or not any(cuentas.bancos.values()):
        informe.anotar("SIN_REGISTROS", "falta al menos una de las tres cuentas: no hay nada que cuadrar")

    for nombre, filas, llave in (
        ("cliente", confirmados, "clave"), ("Acuse", cuentas.acuse, "clave"), ("Acuse", cuentas.acuse, "entrega"),
        *((banco, filas, llave) for banco, filas in cuentas.bancos.items() for llave in ("clave", "referencia")),
    ):
        for valor, veces in Counter(f[llave] for f in filas).items():
            if veces > 1:
                informe.anotar("DUPLICADO", f"{nombre}: {llave} {valor} aparece {veces} veces")

    en_acuse = {f["clave"]: f for f in cuentas.acuse}
    abonos = {f["clave"]: (banco, f) for banco, filas in cuentas.bancos.items() for f in filas}

    # 1. Todo lo que al cliente le dijeron «aceptado» está en Acuse, con su importe, y llegó al banco que él pidió.
    for pedido in confirmados:
        llego_a = abonos.get(pedido["entrega"], (None,))[0]
        if llego_a not in (None, DESTINOS[pedido["destino"]]):
            informe.anotar("BANCO_EQUIVOCADO", f"{pedido['clave']}: pidió {pedido['destino']} y llegó a {llego_a}")
        guardado = en_acuse.get(pedido["clave"])
        if guardado is None:
            informe.anotar("PERDIDO", f"{pedido['clave']}: se le aceptó al cliente y Acuse no lo tiene")
        elif guardado["entrega"] != pedido["entrega"]:
            informe.anotar("OTRA_ENTREGA", f"{pedido['clave']}: al cliente se le dio un id que no es el guardado")
        elif _contenido(guardado) != _contenido(pedido):
            informe.anotar(
                "IMPORTE_DISTINTO", f"{pedido['clave']}: cliente {_contenido(pedido)} · Acuse {_contenido(guardado)}")

    # 2. Acuse no tiene nada que nadie haya pedido. Lo que el cliente pidió y nunca le contestaron puede estar o no.
    conocidas = {f["clave"] for f in confirmados} | sin_respuesta
    for clave in en_acuse.keys() - conocidas:
        informe.anotar("SOBRANTE", f"{clave}: está en Acuse y ningún cliente lo pidió")

    # 3. Todo lo que está en Acuse llegó una vez, al banco que tocaba y con su importe.
    for guardado in cuentas.acuse:
        if guardado["estado"] != "ACUSADO":
            informe.anotar("SIN_CONFIRMAR", f"{guardado['clave']}: quedó en {guardado['estado']}")
        abono = abonos.get(guardado["entrega"])
        if abono is None:
            informe.anotar("NO_LLEGO", f"{guardado['clave']}: Acuse la mandó por {guardado['canal']} y no está abonada")
            continue
        banco, fila = abono
        if banco != guardado["canal"]:
            informe.anotar("BANCO_EQUIVOCADO", f"{guardado['clave']}: iba a {guardado['canal']} y llegó a {banco}")
        if _contenido(fila) != _contenido(guardado):
            informe.anotar(
                "IMPORTE_DISTINTO", f"{guardado['clave']}: Acuse {_contenido(guardado)} · {banco} {_contenido(fila)}")
        if int(fila["conflictos"]):
            informe.anotar("CONFLICTO", f"{guardado['clave']}: llegó con la misma clave y otro contenido")

    # 4. Los bancos no tienen abonos de más.
    for clave in abonos.keys() - {f["entrega"] for f in cuentas.acuse}:
        informe.anotar("SOBRANTE", f"{clave}: {abonos[clave][0]} lo abonó y Acuse no lo mandó")

    # 5. Y las sumas, por banco y moneda. Es redundante con lo anterior a propósito: otra forma de equivocarse.
    sumas = {
        "acuse": _sumas((f["canal"], f) for f in cuentas.acuse),
        "bancos": _sumas((banco, f) for banco, filas in cuentas.bancos.items() for f in filas),
    }
    if sumas["acuse"] != sumas["bancos"]:
        informe.anotar("SUMAS", f"Acuse {sumas['acuse']} · bancos {sumas['bancos']}")

    informe.cifras = _cifras(cuentas, abonos, confirmados, sin_respuesta, sumas["bancos"])
    return informe


def _sumas(filas) -> dict[str, int]:
    total: dict[str, int] = defaultdict(int)
    for quien, fila in filas:
        total[f"{quien} {fila['moneda']}".strip()] += int(fila["centavos"])
    return dict(sorted(total.items()))


def _cifras(cuentas: Cuentas, abonos: dict, confirmados: list[Fila], sin_respuesta: set[str], sumas: dict) -> dict:
    demoras = sorted(
        (datetime.fromisoformat(f["acusada_en"]) - datetime.fromisoformat(f["aceptada_en"])).total_seconds()
        for f in cuentas.acuse if f["acusada_en"])
    # El banco contestó que sí al primer intento y esa copia nunca quedó guardada: sólo alguna posterior.
    salvados = [
        f for f in cuentas.acuse
        if f["primer_desenlace"] == "enviado" and f["entrega"] in abonos
        and int(abonos[f["entrega"]][1]["primer_intento"]) > 1
    ]
    dobles = [fila for _, fila in abonos.values() if int(fila["veces"]) > 1]
    return {
        "aceptados": len(confirmados),
        "abonados": len(abonos),
        "sin_respuesta_al_cliente": len(sin_respuesta),
        "centavos_por_banco_y_moneda": sumas,
        "se_habrian_perdido_sin_acuse": len(salvados),
        "centavos_que_se_habrian_perdido": _sumas(("", f) for f in salvados),
        "llegaron_mas_de_una_vez": len(dobles),
        "confirmadas_a_tiempo": sum(1 for d in demoras if d <= A_TIEMPO_S),
        "a_tiempo_s": A_TIEMPO_S,
        "demora_s": {
            nombre: round(demoras[min(len(demoras) - 1, int(len(demoras) * p))], 2)
            for nombre, p in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("maxima", 1.0))
        } if demoras else {},
    }


# ------------------------------------------------------------------------------------------------ control negativo


def _banco(c: Cuentas) -> list[Fila]:
    return next(filas for filas in c.bancos.values() if filas)


def _aceptado(c: Cuentas) -> Fila:
    return next(f for f in c.cliente if f["entrega"])


def _un_centavo_mas(fila: Fila) -> None:
    fila["centavos"] = str(int(fila["centavos"]) + 1)


def _mover_de_banco(c: Cuentas, *, y_acuse_dice_lo_mismo: bool = False) -> None:
    origen = next(banco for banco, filas in c.bancos.items() if filas)
    destino = next((banco for banco in c.bancos if banco != origen), "banco-otro")
    fila = c.bancos[origen].pop()
    c.bancos.setdefault(destino, []).append(fila)
    if y_acuse_dice_lo_mismo:
        next(f for f in c.acuse if f["entrega"] == fila["clave"])["canal"] = destino


#: Cada una, con el motivo por el que tiene que salir a la luz.
ALTERACIONES: dict[str, tuple[str, Callable[[Cuentas], object]]] = {
    "un abono que falta en el banco": ("NO_LLEGO", lambda c: _banco(c).pop()),
    "un abono repetido con otra clave": (
        "DUPLICADO", lambda c: _banco(c).append({**_banco(c)[0], "clave": "otra-clave"})),
    "un abono que nadie mandó": (
        "SOBRANTE", lambda c: _banco(c).append({**_banco(c)[0], "clave": "nadie", "referencia": "nadie"})),
    "un centavo de más en el banco": ("IMPORTE_DISTINTO", lambda c: _un_centavo_mas(_banco(c)[0])),
    "un centavo de más en lo que pidió el cliente": ("IMPORTE_DISTINTO", lambda c: _un_centavo_mas(_aceptado(c))),
    "un abono que fue al otro banco": ("BANCO_EQUIVOCADO", _mover_de_banco),
    "un pago que Acuse mandó al banco que no era": (
        "BANCO_EQUIVOCADO", lambda c: _mover_de_banco(c, y_acuse_dice_lo_mismo=True)),
    "la misma clave con otro contenido": ("CONFLICTO", lambda c: _banco(c)[0].update(conflictos="1")),
    "un aceptado que Acuse no tiene": ("PERDIDO", lambda c: c.cliente.append({**_aceptado(c), "clave": "perdido"})),
    "un id que no es el que se le dio al cliente": ("OTRA_ENTREGA", lambda c: _aceptado(c).update(entrega="otra")),
    "una entrega que nadie pidió": (
        "SOBRANTE", lambda c: c.acuse.append({**c.acuse[0], "clave": "nadie", "entrega": "nadie"})),
    "una entrega que quedó sin confirmar": ("SIN_CONFIRMAR", lambda c: c.acuse[0].update(estado="ENVIADO")),
    "las tres cuentas vacías": (
        "SIN_REGISTROS", lambda c: (c.cliente.clear(), c.acuse.clear(), c.bancos.clear())),
}


def control_negativo(cuentas: Cuentas) -> dict[str, bool]:
    """Altera una copia de las cuentas de cada manera y dice si el cuadre lo notó, por el motivo correcto."""
    notadas = {}
    for nombre, (esperado, alterar) in ALTERACIONES.items():
        copia = copy.deepcopy(cuentas)
        alterar(copia)
        notadas[nombre] = esperado in {tipo for tipo, _ in cuadrar(copia).hallazgos}
    return notadas


# ------------------------------------------------------------------------------------------------------- consola


def leer(carpeta: Path) -> Cuentas:
    def filas(ruta: Path) -> list[Fila]:
        with ruta.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    return Cuentas(filas(carpeta / "cliente.csv"), filas(carpeta / "acuse.csv"),
                   {r.stem: filas(r) for r in sorted(carpeta.glob("banco-*.csv"))})


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("carpeta", type=Path)
    a.add_argument("--control-negativo", action="store_true")
    o = a.parse_args()
    cuentas = leer(o.carpeta)
    informe = cuadrar(cuentas)
    salida = {"cuadra": informe.cuadra, **informe.cifras, "hallazgos": Counter(t for t, _ in informe.hallazgos)}
    if o.control_negativo:
        salida["control_negativo"] = control_negativo(cuentas)
    (o.carpeta / "cuadre.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(salida, ensure_ascii=False, indent=1))
    for tipo, detalle in informe.hallazgos[:20]:
        print(f"  {tipo}: {detalle}", file=sys.stderr)
    return 0 if informe.cuadra and all(salida.get("control_negativo", {}).values()) else 1


if __name__ == "__main__":
    sys.exit(main())
