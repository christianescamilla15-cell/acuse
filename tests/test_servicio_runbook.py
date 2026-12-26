"""A media noche se teclea lo que dice el RUNBOOK. Aquí se teclea antes: sus comandos, tal como están escritos.

Lo único que se cambia es ``kubectl``, que entrega la llave de prueba, y ``curl``, que en vez de salir a la red dice con
qué lo llamaron. Esa misma petición se le hace a la API de verdad.
"""
from __future__ import annotations

import base64
import re
import subprocess

from acuse.servicio.mensajes import Desenlace

from apoyo import RAIZ_REPO
from apoyo_servicio import CLIENTES, Escena, aceptar, mandar

RUNBOOK = (RAIZ_REPO / "RUNBOOK.md").read_text(encoding="utf-8")
FUNCION = re.search(r"^operacion\(\) \{.*?^\}$", RUNBOOK, re.M | re.S).group()
COMANDOS = re.findall(r"`(operacion (?:GET|POST) [^`]+)`", RUNBOOK)


def teclear(comando: str) -> tuple[str, str, dict[str, str], str]:
    llave = base64.b64encode(CLIENTES["operacion"][0]).decode()
    guion = f"""set -eu
kubectl() {{ [ "$*" = "-n acuse get secret llaves-clientes -o jsonpath={{.data.operacion}}" ] && printf %s '{llave}'; }}
curl() {{ printf '%s\\0' "$@"; }}
API=http://acuse
{FUNCION}
{comando}
"""
    args = subprocess.run(["bash", "-c", guion], capture_output=True, text=True, check=True).stdout.split("\0")
    valor = {args[i]: args[i + 1] for i in range(len(args) - 1) if args[i] in ("-X", "--data-raw")}
    encabezados = dict(args[i + 1].split(": ", 1) for i in range(len(args) - 1) if args[i] == "-H")
    url = next(a for a in args if a.startswith("http://acuse/"))
    return valor["-X"], url.removeprefix("http://acuse"), encabezados, valor["--data-raw"]


def test_lo_que_se_teclea_segun_el_runbook_lo_acepta_el_servicio():
    assert [c.split()[2].rsplit(">", 1)[-1] for c in COMANDOS] == ["", "", "/reintento", "/cierre"]
    with Escena() as escena:
        entrega = aceptar(escena.fabrica, escena.reloj)
        for comando in COMANDOS:
            if " POST " in comando:       # sólo se reabre o se cierra lo que está apartado
                mandar(escena.fabrica, escena.reloj, Desenlace.RECHAZO)
            metodo, ruta, encabezados, cuerpo = teclear(
                comando.replace("<id>", entrega).replace("<quién>", "Ana").replace("<por qué>", "Se pagó en caja"))
            respuesta = escena.sin_firma.request(metodo, ruta, headers=encabezados, content=cuerpo.encode())
            assert respuesta.is_success, (comando, respuesta.status_code, respuesta.text)
