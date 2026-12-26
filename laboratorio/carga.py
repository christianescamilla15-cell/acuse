"""Un cliente que pide pagos a ritmo constante y anota, por su cuenta, cuáles le aceptaron.

    python -m laboratorio.carga --url http://localhost:30080 --por-segundo 40 --segundos 480 --salida evidencia/

Modelo abierto: cada pedido sale a su hora aunque los anteriores no hayan contestado, y su demora se cuenta desde esa
hora. Si se esperara la respuesta para mandar el siguiente, una caída del servicio frenaría la carga y los números
saldrían bonitos justo cuando el servicio está peor.

Lo que hace un cliente de verdad también está aquí: repite con la misma clave si no le contestan, a veces manda dos
veces lo mismo, y a veces se equivoca y reusa una clave o pide un destino que no existe.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import httpx2

from laboratorio.cliente import Firmante

BUENAS = {"200", "202", "422"}
PACIENCIA_S = 120            # cuánto insiste un cliente con el mismo pago antes de darse por vencido
COLUMNAS = ["clave", "referencia", "centavos", "moneda", "destino", "entrega", "programada", "aceptada", "intentos"]


@dataclass
class Pago:
    n: int
    clave: str
    referencia: str
    centavos: int
    moneda: str
    destino: str

    def cuerpo(self, *, centavos: int | None = None, destino: str | None = None) -> dict:
        c = self.centavos if centavos is None else centavos
        return {"referencia": self.referencia, "importe": f"{c // 100}.{c % 100:02d}", "moneda": self.moneda,
                "atributos": {"destino": destino or self.destino}}


def pagos(cuantos: int, semilla: int) -> list[Pago]:
    """Siempre los mismos para la misma semilla: una corrida se puede repetir y comparar."""
    azar = random.Random(semilla)
    return [
        Pago(n, f"carga-{semilla}-{n:07d}", f"LIQ-{semilla}-{n:07d}", azar.randint(100, 9_999_999),
             "MXN" if azar.random() < 0.9 else "USD", azar.choice(("NORTE", "SUR")))
        for n in range(cuantos)
    ]


@dataclass
class Bitacora:
    arranque: float = 0.0
    intentos: list[tuple[float, float, str]] = field(default_factory=list)    # (segundo, demora_ms, respuesta)
    aceptados: list[dict] = field(default_factory=list)
    demoras_ms: list[float] = field(default_factory=list)                     # desde la hora programada
    raros: list[str] = field(default_factory=list)                            # respuestas que contradicen el contrato


async def pedir(cliente: httpx2.AsyncClient, b: Bitacora, clave: str, cuerpo: dict) -> tuple[int, dict, int]:
    """Insiste con la MISMA clave hasta tener una respuesta que signifique algo. (código, cuerpo, intentos)."""
    limite, espera, intentos = time.monotonic() + PACIENCIA_S, 0.2, 0
    while True:
        intentos += 1
        inicio = time.monotonic()
        try:
            r = await cliente.post("/v1/trabajos", json=cuerpo, headers={"Idempotency-Key": clave})
            respuesta = str(r.status_code)
        except httpx2.HTTPError as exc:
            r, respuesta = None, type(exc).__name__
        b.intentos.append((inicio - b.arranque, (time.monotonic() - inicio) * 1000, respuesta))
        if r is not None and r.status_code < 500:
            return r.status_code, r.json(), intentos
        if time.monotonic() > limite:
            return 0, {}, intentos
        pedida = float(r.headers.get("Retry-After", 0)) if r is not None else 0.0
        await asyncio.sleep(pedida + espera * random.uniform(0.5, 1))
        espera = min(espera * 2, 3)


async def un_pago(cliente: httpx2.AsyncClient, b: Bitacora, pago: Pago, hora: float) -> None:
    await asyncio.sleep(max(0.0, b.arranque + hora - time.monotonic()))

    if pago.n % 200 == 7:                # pide un destino que no existe: debe decirlo, no mandarlo a cualquiera
        codigo, r, _ = await pedir(cliente, b, f"{pago.clave}-x", pago.cuerpo(destino="OESTE"))
        if (codigo, r.get("error")) != (422, "sin_ruta"):
            b.raros.append(f"{pago.clave}: destino inexistente contestó {codigo} {r.get('error')}")

    if pago.n % 50 == 3:                 # doble clic: la misma petición dos veces al mismo tiempo
        respuestas = await asyncio.gather(*(pedir(cliente, b, pago.clave, pago.cuerpo()) for _ in range(2)))
        if len({r.get("entrega") for _, r, _ in respuestas}) != 1:
            b.raros.append(f"{pago.clave}: el doble clic creó dos entregas")
        if sum(codigo == 202 for codigo, _, _ in respuestas) > 1:
            b.raros.append(f"{pago.clave}: las dos peticiones del doble clic dijeron ser la nueva")
        codigo, r, intentos = respuestas[0]
    else:
        codigo, r, intentos = await pedir(cliente, b, pago.clave, pago.cuerpo())

    ahora = time.monotonic() - b.arranque
    if codigo not in (0, 200, 202):
        b.raros.append(f"{pago.clave}: contestó {codigo} {r}")
        return
    # Sin respuesta (0) se anota igual, sin entrega: puede haber quedado o no, y el cuadre lo trata aparte.
    b.aceptados.append(dict(zip(COLUMNAS, (
        pago.clave, pago.referencia, pago.centavos, pago.moneda, pago.destino, r.get("entrega", ""),
        round(hora, 3), round(ahora, 3) if codigo else "", intentos), strict=True)))
    if codigo:
        b.demoras_ms.append((ahora - hora) * 1000)

    if codigo and pago.n % 200 == 11:    # reusa la clave con un centavo más: ni lo acepta ni cambia el original
        codigo, r, _ = await pedir(cliente, b, pago.clave, pago.cuerpo(centavos=pago.centavos + 1))
        if (codigo, r.get("error")) != (422, "clave_reusada"):
            b.raros.append(f"{pago.clave}: clave reusada contestó {codigo} {r.get('error')}")


def percentil(valores: list[float], p: float) -> float:
    orden = sorted(valores)
    return round(orden[min(len(orden) - 1, int(len(orden) * p))], 1) if orden else 0.0


def resumen(b: Bitacora, por_segundo: float, segundos: int) -> dict:
    return {
        "pedidos_por_segundo": por_segundo, "segundos": segundos,
        "aceptados": sum(1 for a in b.aceptados if a["entrega"]),
        "sin_respuesta": sum(1 for a in b.aceptados if not a["entrega"]),
        "intentos": len(b.intentos),
        "respuestas": dict(Counter(r for _, _, r in b.intentos).most_common()),
        "repetidos_por_el_cliente": sum(1 for a in b.aceptados if a["intentos"] > 1),
        "demora_ms": {f"p{int(p * 100)}": percentil(b.demoras_ms, p) for p in (0.5, 0.95, 0.99)},
        "raros": b.raros[:20], "cuantos_raros": len(b.raros),
        "mal_por_segundo": sorted(Counter(int(t) for t, _, r in b.intentos if r not in BUENAS).items()),
    }


async def correr(url: str, firmante: Firmante, por_segundo: float, segundos: int, semilla: int) -> Bitacora:
    b = Bitacora()
    limites = httpx2.Limits(max_connections=200, max_keepalive_connections=50)
    paciencia = httpx2.Timeout(4, connect=2, pool=30)
    async with httpx2.AsyncClient(base_url=url, auth=firmante, limits=limites, timeout=paciencia) as cliente:
        b.arranque = time.monotonic()
        await asyncio.gather(*(
            un_pago(cliente, b, pago, pago.n / por_segundo) for pago in pagos(int(por_segundo * segundos), semilla)))
    return b


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--url", required=True)
    a.add_argument("--por-segundo", type=float, default=40)
    a.add_argument("--segundos", type=int, default=60)
    a.add_argument("--semilla", type=int, default=2026)
    a.add_argument("--cliente", default="tienda", help="con su llave en TF_VAR_llaves_clientes")
    a.add_argument("--salida", type=Path, required=True)
    o = a.parse_args()
    firmante = Firmante(o.cliente, json.loads(os.environ["TF_VAR_llaves_clientes"])[o.cliente].encode())
    o.salida.mkdir(parents=True, exist_ok=True)
    (o.salida / "arranque.txt").write_text(f"{time.time():.3f}\n", encoding="utf-8")
    b = asyncio.run(correr(o.url, firmante, o.por_segundo, o.segundos, o.semilla))
    with (o.salida / "cliente.csv").open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, COLUMNAS)
        escritor.writeheader()
        escritor.writerows(sorted(b.aceptados, key=lambda fila: fila["clave"]))
    r = resumen(b, o.por_segundo, o.segundos)
    (o.salida / "carga.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "mal_por_segundo"}, ensure_ascii=False, indent=1))
    return 1 if b.raros else 0


if __name__ == "__main__":
    sys.exit(main())
