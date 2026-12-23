"""Dibuja una corrida del laboratorio: arriba lo que ve quien manda; abajo, lo que de verdad pasó.

    python -m laboratorio.grafica docs/evidencia

Lee `evidencia.json` y `series.json` de esa carpeta y deja ahí un SVG por idioma y por fondo. No usa bibliotecas: sale
idéntico en cualquier máquina, y por eso una prueba puede comprobar que la gráfica guardada es la de la evidencia
guardada.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from collections.abc import Callable
from html import escape
from pathlib import Path

ANCHO, ALTO, IZQUIERDA, DERECHA = 960, 600, 48, 944
ARRIBA, ABAJO = (150, 260), (324, 490)              # las dos franjas: de qué altura a qué altura
LIMITE_S = 60                                       # la edad que hace sonar EntregaAtorada
CORTADO, VECINO = "banco-norte", "banco-sur"
FONDOS = {
    "claro": {"fondo": "#ffffff", "tinta": "#191919", "apoyo": "#666666", "reja": "#e6e6e6", "ficha": "#efefef",
              CORTADO: "#257de0", VECINO: "#f47230", "alarma": "#dc3c3d"},
    "oscuro": {"fondo": "#191919", "tinta": "#efefef", "apoyo": "#9c9c9c", "reja": "#333333", "ficha": "#383838",
               CORTADO: "#338ced", VECINO: "#e76624", "alarma": "#dc3c3d"},
}
DICHOS = {
    "es": {
        "titulo": "Alguien borra una regla de red: los envíos exitosos suben y no se confirma ni un pago",
        "corrida": "{ritmo:g} pagos por segundo durante {minutos:g} minutos, con ocho fallas. "
                   "Se aceptaron {aceptados:,} y se abonaron {abonados:,}.",
        "arriba": "Lo que ve quien manda: envíos por segundo a los que el banco contestó que sí",
        "abajo": "Lo que de verdad pasó: segundos que lleva esperando el pago más viejo sin confirmar",
        "alarma": "▲ suena la alarma", "limite": "límite: {limite} s",
        "descripcion": "Con la regla borrada, los envíos contestados por {cortado} suben, porque lo que nadie confirma "
                       "se manda otra vez. La edad del pago más viejo sin confirmar llega a {peor:.0f} segundos. "
                       "{vecino} no se atrasa.",
        "fallas": ("Muere una réplica de la API", "Muere un despachador", "Muere el banco con pagos en memoria",
                   "Muere la base primaria", "Alguien borra a mano una regla de red",
                   "Se despliega una versión que no arranca", "Se vacía el nodo de la base primaria",
                   "Kubernetes deja de contestar"),
    },
    "en": {
        "titulo": "Someone deletes a network rule: successful sends go up and not one payment is confirmed",
        "corrida": "{ritmo:g} payments per second for {minutos:g} minutes, with eight failures. "
                   "{aceptados:,} accepted, {abonados:,} credited.",
        "arriba": "What the sender sees: sends per second the bank answered with a yes",
        "abajo": "What really happened: seconds the oldest unconfirmed payment has been waiting",
        "alarma": "▲ the alert fires", "limite": "limit: {limite} s",
        "descripcion": "With the rule gone, sends answered by {cortado} go up, because whatever nobody confirms goes "
                       "out again. The age of the oldest unconfirmed payment reaches {peor:.0f} seconds. {vecino} "
                       "doesn't fall behind.",
        "fallas": ("An API replica dies", "A dispatcher dies", "The bank dies with payments in memory",
                   "The primary database dies", "Someone deletes a network rule by hand",
                   "A version that can't start is deployed", "The primary database's node is drained",
                   "Kubernetes stops answering"),
    },
}
Puntos = list[list[float]]
Escala = Callable[[float], float]


def marcas(maximo: float, cuantas: int = 4) -> list[float]:
    """De cero a donde alcance, en pasos como los que alguien pondría a mano: 1, 2, 2.5 o 5 por una potencia de diez."""
    crudo = maximo / cuantas
    potencia = 10 ** math.floor(math.log10(crudo))
    paso = next(p * potencia for p in (1, 2, 2.5, 5, 10) if p * potencia >= crudo)
    return [paso * i for i in range(math.ceil(maximo / paso) + 1)]


def trazo(puntos: Puntos, x: Escala, y: Escala, hueco: float = 15) -> str:
    """Donde no hubo lecturas la línea se corta: una recta ahí sería un dato que nadie midió."""
    partes, antes = [], -math.inf
    for t, valor in puntos:
        partes.append(f"{'L' if t - antes <= hueco else 'M'}{x(t):.1f} {y(valor):.1f}")
        antes = t
    return "".join(partes)


def tramos(puntos: Puntos, hueco: float = 15) -> list[tuple[float, float]]:
    """De cuándo a cuándo estuvo sonando una alarma."""
    juntos: list[tuple[float, float]] = []
    for t, _ in puntos:
        if juntos and t - juntos[-1][1] <= hueco:
            juntos[-1] = (juntos[-1][0], t)
        else:
            juntos.append((t, t))
    return juntos


def texto(x: float, y: float, dice: str, clase: str = "", ancla: str = "start") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" class="{clase}" text-anchor="{ancla}">{escape(dice)}</text>'


def franja(series: dict[str, Puntos], alturas: tuple[int, int], x: Escala, c: dict[str, str], titulo: str,
           minimo: float = 1) -> tuple[list[str], Escala]:
    techo, piso = alturas
    eje = marcas(max([minimo, *(v for puntos in series.values() for _, v in puntos)]))

    def y(valor: float) -> float:
        return piso - (piso - techo) * valor / eje[-1]

    partes = [texto(IZQUIERDA, techo - 14, titulo, "rotulo")]
    for marca in eje:
        partes += [f'<path d="M{IZQUIERDA} {y(marca):.1f}H{DERECHA}" stroke="{c["reja"]}"/>',
                   texto(IZQUIERDA - 8, y(marca) + 4, f"{marca:g}", "eje", "end")]
    # El vecino va encima: es la línea que casi no se mueve, y taparla escondería justo eso.
    partes += [f'<path d="{trazo(series[banco], x, y)}" class="linea" stroke="{c[banco]}"/>'
               for banco in (CORTADO, VECINO)]
    return partes, y


def dibujar(evidencia: dict, series: dict, idioma: str, fondo: str) -> str:
    c, dice, fallas = FONDOS[fondo], DICHOS[idioma], evidencia["fallas"]
    ritmo, dura = evidencia["configuracion"]["por_segundo"], evidencia["configuracion"]["segundos"]
    aceptados, abonados = (evidencia["cuentas"]["cuadre"][k] for k in ("aceptados", "abonados"))

    def x(segundo: float) -> float:
        return IZQUIERDA + (DERECHA - IZQUIERDA) * segundo / dura

    def adentro(por_banco: dict[str, Puntos]) -> dict[str, Puntos]:
        return {banco: [p for p in puntos if 0 <= p[0] <= dura] for banco, puntos in por_banco.items()}

    enviados, edades = adentro(series["envios_bien_por_s"]), adentro(series["edad_s"])
    arriba, _ = franja(enviados, ARRIBA, x, c, dice["arriba"])
    abajo, y = franja(edades, ABAJO, x, c, dice["abajo"], minimo=LIMITE_S * 1.5)

    partes = [
        texto(IZQUIERDA - 32, 30, dice["titulo"], "titulo"),
        texto(IZQUIERDA - 32, 52, dice["corrida"].format(
            ritmo=ritmo, minutos=dura / 60, aceptados=aceptados, abonados=abonados), "apoyo"),
    ]
    for i, banco in enumerate((CORTADO, VECINO)):
        lugar = IZQUIERDA - 32 + i * 120
        partes += [f'<path d="M{lugar} 76h18" class="linea" stroke="{c[banco]}"/>',
                   texto(lugar + 26, 80, banco, "apoyo")]

    for i, falla in enumerate(fallas, 1):
        donde = x(falla["segundo"])
        partes += [f'<path d="M{donde:.1f} 114V{ABAJO[1]}" stroke="{c["apoyo"]}" stroke-opacity=".45"/>',
                   f'<circle cx="{donde:.1f}" cy="104" r="10" fill="{c["ficha"]}"/>',
                   texto(donde, 108, str(i), "ficha", "middle")]

    for desde, hasta in tramos(series["alarmas"].get(f"EntregaAtorada·{CORTADO}", [])):
        partes += [f'<rect x="{x(desde):.1f}" y="{ABAJO[0]}" width="{x(hasta) - x(desde):.1f}" '
                   f'height="{ABAJO[1] - ABAJO[0]}" fill="{c["alarma"]}" fill-opacity=".12"/>',
                   texto(x(hasta) + 10, ABAJO[0] + 38, dice["alarma"], "rotulo")]
    partes += arriba + abajo
    partes += [f'<path d="M{IZQUIERDA} {y(LIMITE_S):.1f}H{DERECHA}" stroke="{c["apoyo"]}" stroke-width="1.5" '
               'stroke-dasharray="6 4"/>',
               texto(DERECHA, y(LIMITE_S) - 7, dice["limite"].format(limite=LIMITE_S), "apoyo", "end")]

    cuando, peor = max(edades[CORTADO], key=lambda p: p[1])
    partes += [f'<circle cx="{x(cuando):.1f}" cy="{y(peor):.1f}" r="5" fill="{c[CORTADO]}" stroke="{c["fondo"]}" '
               'stroke-width="2"/>', texto(x(cuando) - 10, y(peor) + 4, f"{peor:.0f} s", "rotulo", "end")]

    partes += [texto(x(minuto * 60), ABAJO[1] + 20, f"{minuto} min" if minuto else "0", "eje",
                     "end" if minuto * 60 == dura else "middle") for minuto in range(0, dura // 60 + 1, 2)]
    for i, (_, nombre) in enumerate(zip(fallas, dice["fallas"], strict=True)):
        partes.append(texto(IZQUIERDA - 32 + (i % 3) * 312, ABAJO[1] + 56 + (i // 3) * 20, f"{i + 1} · {nombre}",
                            "apoyo"))

    descripcion = dice["descripcion"].format(cortado=CORTADO, vecino=VECINO, peor=peor)
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ANCHO} {ALTO}" role="img" aria-labelledby="t d">',
        f'<title id="t">{escape(dice["titulo"])}</title><desc id="d">{escape(descripcion)}</desc>',
        '<style>text{font:13px system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;fill:' + c["tinta"] + '}'
        '.titulo{font-size:19px;font-weight:600}.rotulo{font-weight:600}.ficha{font-size:12px;font-weight:600}'
        # Las rayas de las fallas cruzan toda la gráfica: el texto se abre paso con un borde del color del fondo.
        '.rotulo,.apoyo{paint-order:stroke;stroke:' + c["fondo"] + ';stroke-width:6px;stroke-linejoin:round}'
        '.apoyo,.eje{fill:' + c["apoyo"] + '}.eje{font-size:12px;font-variant-numeric:tabular-nums}'
        '.linea{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}</style>',
        f'<rect width="{ANCHO}" height="{ALTO}" fill="{c["fondo"]}"/>', *partes, "</svg>", ""])


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("carpeta", type=Path)
    a.add_argument("--revisar", action="store_true", help="no escribe: falla si la gráfica guardada no es la de aquí")
    o = a.parse_args()
    evidencia, series = (json.loads((o.carpeta / f"{cual}.json").read_text(encoding="utf-8"))
                         for cual in ("evidencia", "series"))
    viejas = []
    for idioma, fondo in itertools.product(DICHOS, FONDOS):
        archivo, dibujo = o.carpeta / f"corrida-{idioma}-{fondo}.svg", dibujar(evidencia, series, idioma, fondo)
        if not o.revisar:
            archivo.write_text(dibujo, encoding="utf-8")
        elif not archivo.is_file() or archivo.read_text(encoding="utf-8") != dibujo:
            viejas.append(archivo)
    for archivo in viejas:
        print(f"{archivo} no es la de esta evidencia: vuélvela a sacar", file=sys.stderr)
    return 1 if viejas else 0


if __name__ == "__main__":
    sys.exit(main())
