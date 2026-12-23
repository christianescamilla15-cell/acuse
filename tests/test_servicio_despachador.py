"""El despachador y la traducción de lo que contesta un receptor."""
from __future__ import annotations

import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pytest
from sqlalchemy.exc import OperationalError

from acuse.modelo import EstadoEntrega
from acuse.servicio import libro
from acuse.servicio.ajustes import CanalHTTP, Rutas
from acuse.servicio.despachador import Despachador, atender_salud, retroceso
from acuse.servicio.envio import Mensajero
from acuse.servicio.medidas import Medidas
from acuse.servicio.mensajes import Desenlace, Envio

from apoyo_servicio import RUTAS, Escena, aceptar, ajustes, pedido

ENVIO = Envio("abc", "banco-norte", b'{"importe":"1.00"}', 3)


def mensajero(respuesta) -> Mensajero:
    return Mensajero(httpx2.Client(transport=httpx2.MockTransport(respuesta)), RUTAS)


def test_cada_envio_lleva_su_clave_y_su_numero_de_intento():
    vistas = []
    mensajero(lambda p: vistas.append(p) or httpx2.Response(202)).enviar(ENVIO)
    [p] = vistas
    assert str(p.url) == "http://banco-norte/v1/liquidaciones" and p.content == ENVIO.carga
    assert (p.headers["idempotency-key"], p.headers["acuse-intento"]) == ("abc", "3")


@pytest.mark.parametrize("codigo, esperado", [
    (200, Desenlace.DEPOSITADO), (202, Desenlace.DEPOSITADO),
    # Habla de esta entrega: repetirla igual no la arregla.
    (400, Desenlace.RECHAZO), (413, Desenlace.RECHAZO), (415, Desenlace.RECHAZO), (422, Desenlace.RECHAZO),
    # Habla del receptor o del camino, y le pasa a todas: se arregla de aquel lado y se sigue.
    (500, Desenlace.FALLA), (503, Desenlace.FALLA), (408, Desenlace.FALLA), (429, Desenlace.FALLA),
    (302, Desenlace.FALLA), (401, Desenlace.FALLA), (403, Desenlace.FALLA), (404, Desenlace.FALLA),
    (409, Desenlace.FALLA),     # «esa clave la estoy atendiendo ahora mismo»
])
def test_lo_que_contesta_el_receptor_decide_si_se_reintenta(codigo, esperado):
    assert mensajero(lambda _: httpx2.Response(codigo)).enviar(ENVIO).desenlace is esperado


class CuerpoSinFin(httpx2.SyncByteStream):
    leidos = 0

    def __iter__(self):
        while True:
            self.leidos += 1
            assert self.leidos < 5, "se quedó leyendo algo que nunca acaba"
            yield b"y otra cosa "


def test_un_banco_que_no_deja_de_hablar_no_detiene_al_despachador():
    cuerpo = CuerpoSinFin()
    resultado = mensajero(lambda _: httpx2.Response(202, stream=cuerpo)).enviar(ENVIO)
    assert (resultado.desenlace, cuerpo.leidos) == (Desenlace.DEPOSITADO, 0)


def test_la_conexion_se_vuelve_a_usar_si_el_banco_contesta_sin_cuerpo():
    """Con un servidor de verdad: lo que se cuida es el protocolo, y un transporte simulado no lo tiene."""
    puertos = set()

    class Banco(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            puertos.add(self.client_address[1])
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Banco)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    rutas = Rutas([CanalHTTP("banco-norte", f"http://127.0.0.1:{servidor.server_address[1]}/", 10)], [])
    try:
        with httpx2.Client(timeout=5) as cliente:
            desenlaces = {Mensajero(cliente, rutas).enviar(ENVIO).desenlace for _ in range(3)}
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert (desenlaces, len(puertos)) == ({Desenlace.DEPOSITADO}, 1)


@pytest.mark.parametrize("error", [
    httpx2.ConnectError, httpx2.ReadTimeout, httpx2.RemoteProtocolError, httpx2.PoolTimeout])
def test_no_contestar_tambien_es_un_resultado(error):
    def caer(peticion):
        raise error("se cayó", request=peticion)
    resultado = mensajero(caer).enviar(ENVIO)
    assert resultado.desenlace is Desenlace.FALLA and error.__name__ in resultado.detalle


def test_el_retroceso_se_duplica_con_tope_y_con_azar():
    a = ajustes(retroceso_s=1, retroceso_max_s=30)
    assert [retroceso(a, lambda: 1.0)(n) for n in (1, 2, 3, 5, 6, 60)] == [1, 2, 4, 16, 30, 30]
    assert retroceso(a, lambda: 0.0)(3) == 2, "con el azar más bajo espera la mitad, nunca cero"


def _despachador(escena: Escena, **cambios) -> Despachador:
    return Despachador(escena.fabrica, ajustes(**cambios), escena.mensajero, Medidas(), escena.reloj)


def test_una_vuelta_toma_manda_y_asienta():
    escena = Escena()
    ids = [aceptar(escena.fabrica, escena.reloj, pedido(n)) for n in range(5)]
    d = _despachador(escena, canal="banco-norte")
    with ThreadPoolExecutor(3) as hilos:
        assert (d.vuelta(hilos), d.vuelta(hilos)) == (5, 0)
    assert escena.banco.buzon.qsize() == 5
    with escena.fabrica() as ses:
        assert {libro.consultar(ses, i)[0].estado for i in ids} == {EstadoEntrega.ENVIADO}
    assert b'acuse_envios_total{canal="banco-norte",desenlace="depositado"} 5.0' in d.medidas.texto()


def test_al_pedirle_que_pare_termina_lo_que_ya_tomo():
    """SIGTERM a la mitad de un lote: ni se queda a medias ni toma uno más."""
    escena = Escena()
    for n in range(6):
        aceptar(escena.fabrica, escena.reloj, pedido(n))
    d = _despachador(escena, lote=3, hilos=1)
    original = escena.mensajero.enviar

    def enviar_y_pedir_que_pare(envio):
        d.parar.set()
        return original(envio)
    escena.mensajero.enviar = enviar_y_pedir_que_pare
    d.correr()
    with escena.fabrica() as ses:
        estados = [e.estado for e in (libro.consultar(ses, i)[0] for i in _ids(ses))]
    assert sorted(e.value for e in estados) == ["ENVIADO"] * 3 + ["PENDIENTE"] * 3


def _ids(ses) -> list[str]:
    from acuse.persistencia import EntregaORM
    return [e.id for e in ses.query(EntregaORM)]


def test_sin_base_el_despachador_insiste_y_no_se_da_por_muerto():
    """Reiniciarlo no levanta la base: si la sonda de vida lo matara, sólo agregaría ruido a la caída."""
    escena = Escena()
    d = _despachador(escena)
    vueltas = []

    def sin_base(_hilos):
        vueltas.append(1)
        if len(vueltas) == 2:
            d.parar.set()
        raise OperationalError("select 1", {}, ConnectionError("la primaria se fue"))
    d.vuelta = sin_base
    d.correr()
    assert len(vueltas) == 2 and d.vivo()
    assert b"acuse_despachador_tropiezos_total" in d.medidas.texto()
    escena.reloj.avanzar(3600)
    assert not d.vivo(), "si de verdad deja de dar vueltas, la sonda sí lo nota"


def test_la_salud_y_las_medidas_se_consultan_por_http():
    escena = Escena()
    d = _despachador(escena)
    servidor = atender_salud(d, 0)
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    try:
        assert urllib.request.urlopen(f"{base}/salud", timeout=5).read() == b"vivo\n"
        assert b"acuse_envios" in urllib.request.urlopen(f"{base}/metrics", timeout=5).read()
        escena.reloj.avanzar(3600)
        for ruta, codigo in (("/salud", 503), ("/otra", 404)):
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(base + ruta, timeout=5)
            assert error.value.code == codigo
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert "salud" not in {h.name for h in threading.enumerate() if h.is_alive() and h.name == "salud"}
