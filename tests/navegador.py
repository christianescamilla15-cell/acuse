"""Un Chrome sin ventana para ver la demo como quien la visita, con las cabeceras con que se publica.

Chrome recibe las órdenes por los descriptores 3 y 4 (``--remote-debugging-pipe``), un JSON por mensaje: así no hace
falta instalar nada más.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
PLAZO_S = 60


class _Publicada(SimpleHTTPRequestHandler):
    """Sirve la carpeta con las cabeceras de su ``vercel.json``: la página tiene que funcionar bajo su propia CSP."""

    def end_headers(self) -> None:
        reglas = json.loads((Path(self.directory) / "vercel.json").read_text(encoding="utf-8"))["headers"]
        for cabecera in next(r["headers"] for r in reglas if r["source"] == "/(.*)"):
            self.send_header(cabecera["key"], cabecera["value"])
        super().end_headers()

    def log_message(self, *_) -> None:
        """Lo que pide la página no le interesa a quien lee la salida de las pruebas."""


@contextmanager
def _servir(carpeta: Path) -> Iterator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(_Publicada, directory=str(carpeta))) as servidor:
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{servidor.server_port}/"
        servidor.shutdown()


@contextmanager
def _chrome(perfil: Path) -> Iterator[tuple[Callable[..., dict], list[dict]]]:
    """Entrega ``pedir(método, **parámetros)`` y la lista de todo lo que Chrome va contando."""
    chrome = subprocess.Popen(
        ["sh", "-c", 'exec "$@" 3<&0 4>&1 >/dev/null 2>&1', "sh", CHROME, "--headless=new", "--remote-debugging-pipe",
         f"--user-data-dir={perfil}", "--no-first-run", "--force-prefers-reduced-motion", "about:blank"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    alto = threading.Timer(PLAZO_S, chrome.kill)        # si se atora, se corta la salida y la prueba falla sin colgarse
    alto.start()
    contado: list[dict] = []
    sesion: dict[str, str] = {}

    def mensajes() -> Iterator[dict]:
        resto = b""
        while trozo := chrome.stdout.read1():
            *completos, resto = (resto + trozo).split(b"\0")
            yield from map(json.loads, completos)
        raise AssertionError(f"Chrome se cerró, o no terminó en {PLAZO_S} s")

    pendientes = mensajes()

    def pedir(metodo: str, hasta: str | None = None, **parametros) -> dict:
        numero = len(contado) + 1
        orden = {"id": numero, "method": metodo, "params": parametros, **sesion}
        chrome.stdin.write(json.dumps(orden).encode() + b"\0")
        chrome.stdin.flush()
        respuesta, llego = None, hasta is None
        while respuesta is None or not llego:
            contado.append(mensaje := next(pendientes))
            respuesta = mensaje if mensaje.get("id") == numero else respuesta
            llego = llego or mensaje.get("method") == hasta
        return respuesta["result"]

    try:
        pagina = pedir("Target.createTarget", url="about:blank")["targetId"]
        sesion["sessionId"] = pedir("Target.attachToTarget", targetId=pagina, flatten=True)["sessionId"]
        yield pedir, contado
    finally:
        alto.cancel()
        chrome.kill()
        chrome.communicate()


def visitar(carpeta: Path, consulta: str, guion: str, perfil: Path) -> tuple[dict, list[str]]:
    """Abre la página, corre ``guion`` dentro de ella y devuelve lo que contestó y los errores que dejó la consola."""
    with _servir(carpeta) as raiz, _chrome(perfil) as (pedir, contado):
        for dominio in ("Page", "Runtime", "Log"):
            pedir(f"{dominio}.enable")
        pedir("Page.navigate", hasta="Page.loadEventFired", url=raiz + consulta)
        visto = pedir("Runtime.evaluate", expression=f"({guion})()", awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in visto, visto["exceptionDetails"]
        errores = [m["params"]["entry"]["text"] for m in contado
                   if m.get("method") == "Log.entryAdded" and m["params"]["entry"]["level"] == "error"]
        errores += [m["params"]["exceptionDetails"]["exception"]["description"] for m in contado
                    if m.get("method") == "Runtime.exceptionThrown"]
        return visto["result"]["value"], errores
