"""Romper el servicio de ocho maneras mientras entran pagos, y al final cuadrar al centavo.

    python -m laboratorio.caos --pila plataforma/servicios --salida evidencia/

Necesita el clúster arriba y a la mano `docker`, `kubectl`, `terraform` y `helm`; las variables de la pila se pasan
como siempre (`TF_VAR_…`). La carga corre en otro proceso y no se entera de nada: lo que ella anotó es la cuenta del
cliente.

Cada falla dice qué debía pasar y cuánto rato puede quedarse el cliente sin que le acepten un pago. Que el servicio
«aguante» no es una opinión: o las dos cosas se cumplen, o esta corrida sale en rojo.
"""
from __future__ import annotations

import argparse
import base64
import csv
import itertools
import json
import math
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx2

from laboratorio.carga import BUENAS

ACUSE, CORTADO, VECINO = "acuse", "banco-norte", "banco-sur"
SERVICIO, PROMETHEUS = "http://localhost:30080", "http://localhost:30090"
API = "app.kubernetes.io/component=api"
BANCO = "app.kubernetes.io/name=banco"
MAS_VIEJA = "acuse_pendiente_mas_antigua_segundos"

# Lo que Acuse dice, leído de su base con psql: sin pasar por el código que se está comprobando.
CUENTA_ACUSE = """
select e.idempotencia as clave, e.id as entrega, e.referencia, s.centavos, s.moneda, s.canal, e.estado,
       to_char(s.aceptada_en at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"') as aceptada_en,
       to_char(e.acusado_en at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"') as acusada_en,
       (select v.tipo from eventos v where v.entrega_id = e.id and v.tipo in ('enviado', 'fallido', 'apartado')
        order by v.id limit 1) as primer_desenlace
from salidas s join entregas e on e.id = s.entrega_id order by e.idempotencia
"""
CUENTA_BANCO = """
select clave, referencia, centavos, moneda, primer_intento, veces, conflictos from recibidos order by clave
"""


class NoCumplio(Exception):
    """Lo que debía pasar no pasó."""


TROPIEZOS = (NoCumplio, OSError, ValueError, subprocess.TimeoutExpired, httpx2.HTTPError)


def exigir(condicion: object, que: str) -> None:
    if not condicion:
        raise NoCumplio(que)


# ------------------------------------------------------------------------------------------------------ preguntar


def correr(*orden: str, espera: float = 300) -> str:
    r = subprocess.run(orden, capture_output=True, text=True, timeout=espera)
    exigir(r.returncode == 0, f"{' '.join(orden[:6])}… salió con {r.returncode}: {(r.stderr or r.stdout)[-1500:]}")
    return r.stdout


def kubectl(*orden: str, espera: float = 300) -> str:
    return correr("kubectl", *orden, espera=espera)


def esperar(que: str, condicion: Callable[[], object], segundos: float, cada: float = 1.0) -> float:
    """Espera a que se cumpla y devuelve cuánto tardó. Un tropiezo al preguntar es «todavía no»."""
    inicio, ultimo = time.monotonic(), None
    while time.monotonic() - inicio < segundos:
        try:
            if condicion():
                return round(time.monotonic() - inicio, 1)
        except TROPIEZOS as exc:
            ultimo = exc
        time.sleep(cada)
    raise NoCumplio(f"en {segundos:.0f} s no pasó: {que}" + (f" ({ultimo})" if ultimo else ""))


def _prometheus(ruta: str, **pregunta: str) -> list[dict]:
    r = httpx2.get(f"{PROMETHEUS}/api/v1/{ruta}", params=pregunta, timeout=15)
    return r.raise_for_status().json()["data"]["result"]


def medir(consulta: str, *, si_no_hay: float = -1) -> float:
    return max((float(m["value"][1]) for m in _prometheus("query", query=consulta)), default=si_no_hay)


def historia(consulta: str, desde: float, hasta: float, paso: int = 5) -> dict[str, list[list[float]]]:
    """Una serie completa por etiqueta, en segundos desde que arrancó la carga."""
    series = _prometheus("query_range", query=consulta, start=f"{desde:.3f}", end=f"{hasta:.3f}", step=str(paso))
    return {"·".join(m["metric"].values()) or "total": [
        [round(t - desde), round(float(v), 3)] for t, v in m["values"] if math.isfinite(float(v))] for m in series}


def suena(alarma: str, canal: str) -> bool:
    return medir(f'ALERTS{{alertname="{alarma}", canal="{canal}", alertstate="firing"}}') == 1


def pods(etiquetas: str, espacio: str = ACUSE) -> list[dict]:
    todos = json.loads(kubectl("-n", espacio, "get", "pods", "-l", etiquetas, "-o", "json"))["items"]
    return [p for p in todos if "deletionTimestamp" not in p["metadata"]]


def listos(etiquetas: str, espacio: str = ACUSE) -> int:
    return sum(
        any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))
        for p in pods(etiquetas, espacio))


def nodo_de(pod: str, espacio: str = ACUSE) -> str:
    return kubectl("-n", espacio, "get", "pod", pod, "-o", "jsonpath={.spec.nodeName}")


def base(espacio: str = ACUSE) -> dict:
    nombre = "acuse-bd" if espacio == ACUSE else "banco-bd"
    return json.loads(kubectl("-n", espacio, "get", "clusters.postgresql.cnpg.io", nombre, "-o", "json"))["status"]


def base_completa() -> bool:
    return base().get("readyInstances") == 3


def psql(orden: str, espacio: str = ACUSE) -> str:
    return kubectl("-n", espacio, "exec", base(espacio)["currentPrimary"], "-c", "postgres", "--",
                   "psql", "app", "-v", "ON_ERROR_STOP=1", "-qc", orden)


def sql(consulta: str, espacio: str = ACUSE) -> str:
    return psql(f"copy ({' '.join(consulta.split())}) to stdout with csv header", espacio)


def columna(consulta: str) -> list[str]:
    """Lo mismo, cuando es una sola columna sin espacios: sus valores, ya sin el encabezado."""
    return sql(consulta).split()[1:]


def secreto(nombre: str, espacio: str) -> dict[str, str]:
    datos = json.loads(kubectl("-n", espacio, "get", "secret", nombre, "-o", "json"))["data"]
    return {clave: base64.b64decode(valor).decode() for clave, valor in datos.items()}


def en_el_nodo(nodo: str, *orden: str) -> str:
    return correr("docker", "exec", nodo, *orden)


def contenedores_de(pod: str, espacio: str, nodo: str) -> list[str]:
    hallados = en_el_nodo(nodo, "crictl", "ps", "-q", "--label", f"io.kubernetes.pod.namespace={espacio}",
                          "--label", f"io.kubernetes.pod.name={pod}").split()
    exigir(hallados, f"no encontré los contenedores de {pod} en {nodo}")
    return hallados


def avisarle_a(pod: str, espacio: str = ACUSE) -> Callable[[str], str]:
    """Para mandarle señales al proceso de un pod desde su nodo: STOP lo congela, CONT lo suelta y KILL lo mata."""
    nodo = nodo_de(pod, espacio)
    dentro = json.loads(en_el_nodo(nodo, "crictl", "inspect", contenedores_de(pod, espacio, nodo)[0]))
    return lambda senal: en_el_nodo(nodo, "bash", "-c", f"kill -{senal} {int(dentro['info']['pid'])}")


def matar(pod: str, espacio: str = ACUSE) -> None:
    """Un corte de luz: SIGKILL desde el nodo y fuera.

    `kubectl delete --force` solo no basta: todavía le da un par de segundos para despedirse, y con eso un banco
    alcanza a guardar lo que tenía en memoria. Justo lo que se quiere ver es qué pasa cuando no alcanza.
    """
    nodo = nodo_de(pod, espacio)
    en_el_nodo(nodo, "crictl", "stop", "--timeout", "0", *contenedores_de(pod, espacio, nodo))
    kubectl("-n", espacio, "delete", "pod", pod, "--grace-period=0", "--force")


# ---------------------------------------------------------------------------------------------------------- romper


@dataclass
class Falla:
    nombre: str
    se_esperaba: str
    segundo: float                          # desde que arrancó la carga
    tope_sin_aceptar_s: float               # más que esto sin aceptar un pago y la corrida sale en rojo
    duro_s: float = 0.0
    cumplio: bool = False
    con_carga: bool = False
    motivo: str = ""
    medido: dict = field(default_factory=dict)
    # Lo que vio el cliente mientras tanto, sacado de su propia bitácora.
    peticiones_mal: int = 0
    sin_aceptar_s: float = 0.0              # el mayor rato entre dos pagos aceptados


class Laboratorio:
    def __init__(self, pila: str, salida: Path, por_segundo: float, segundos: int) -> None:
        self.pila, self.salida = pila, salida
        self.por_segundo, self.segundos = por_segundo, segundos
        self.fallas: list[Falla] = []
        self.carga: subprocess.Popen | None = None
        self.arranque = 0.0

    def terraform(self, *orden: str, codigos: tuple[int, ...] = (0,)) -> tuple[int, str]:
        r = subprocess.run(["terraform", f"-chdir={self.pila}", *orden, "-no-color", "-input=false"],
                           capture_output=True, text=True, timeout=600)
        dicho = r.stdout + r.stderr
        exigir(r.returncode in codigos, f"terraform {orden[0]} salió con {r.returncode}: {dicho[-1500:]}")
        return r.returncode, dicho

    def aplicar(self, *variables: str, codigos: tuple[int, ...] = (0,)) -> tuple[int, str]:
        return self.terraform("apply", "-auto-approve", *(f"-var={v}" for v in variables), codigos=codigos)

    def empezar(self) -> None:
        with (self.salida / "carga.log").open("w", encoding="utf-8") as bitacora:
            self.carga = subprocess.Popen(
                [sys.executable, "-m", "laboratorio.carga", "--url", SERVICIO, "--por-segundo", str(self.por_segundo),
                 "--segundos", str(self.segundos), "--salida", str(self.salida)], stdout=bitacora, stderr=bitacora)
        esperar("la carga arranca", (self.salida / "arranque.txt").exists, 30, 0.2)
        self.arranque = float((self.salida / "arranque.txt").read_text())

    def ahora(self) -> float:
        return round(time.time() - self.arranque, 1)

    def provocar(self, nombre: str, se_esperaba: str, paso: Callable[[], dict], tope_sin_aceptar_s: float = 2,
                 calma_s: float = 30) -> None:
        """Una a la vez: la siguiente no empieza hasta que ésta terminó de repararse y pasó un rato tranquilo."""
        falla = Falla(nombre, se_esperaba, self.ahora(), tope_sin_aceptar_s)
        self.fallas.append(falla)
        print(f"[{falla.segundo:6.1f} s] {nombre}", flush=True)
        try:
            falla.medido = paso()
            falla.cumplio = True
        except (*TROPIEZOS, LookupError) as exc:
            falla.motivo = f"{type(exc).__name__}: {exc}"
        falla.duro_s = round(self.ahora() - falla.segundo, 1)
        # Una falla provocada cuando ya no entraban pagos no prueba nada.
        falla.con_carga = self.carga is not None and self.carga.poll() is None
        print(f"           {'✓' if falla.cumplio else '✗'} {falla.medido or falla.motivo}", flush=True)
        if not falla.cumplio:
            self.aplicar(codigos=(0, 1))        # que lo que haya quedado roto no ensucie la siguiente
        time.sleep(calma_s)

    # --------------------------------------------------------------------------------------------------- las ocho

    def muere_una_api(self) -> dict:
        victima = pods(API)[0]["metadata"]["name"]
        matar(victima)
        return {"pod": victima, "completa_en_s": esperar("hay 3 réplicas de la API", lambda: listos(API) >= 3, 90)}

    def muere_un_despachador(self) -> dict:
        """Con envíos a medias. Le duran milésimas: buscarlo así casi siempre lo encuentra desocupado, y matarlo
        desocupado no prueba nada. Por eso antes se congela a su banco, que recibe la llamada y no la contesta."""
        canal = f"acuse/canal={CORTADO}"
        victima = pods(canal)[0]["metadata"]["name"]
        en_la_mano = f"select entrega_id from salidas where arriendo like '{victima}:%' and proximo_intento > now()"
        al_despachador = avisarle_a(victima)
        al_banco = [avisarle_a(pod["metadata"]["name"], CORTADO) for pod in pods(BANCO, CORTADO)]
        try:
            for senal in al_banco:
                senal("STOP")
            esperar("está a la mitad de un envío", lambda: columna(en_la_mano), 15, 0.2)
            al_despachador("KILL")
            suyas = columna(en_la_mano)         # el reemplazo tarda segundos en arrancar: esto es lo que dejó el muerto
        finally:
            for senal in al_banco:
                senal("CONT")
        exigir(suyas, "cuando murió no tenía nada en la mano")
        lista = ", ".join(f"'{entrega}'" for entrega in suyas)
        sin_confirmar = f"select entrega_id from salidas where abierta and entrega_id in ({lista})"
        confirmadas = esperar("otro termina lo que éste dejó a medias", lambda: not columna(sin_confirmar), 60)
        esperar("hay 2 despachadores", lambda: listos(canal) >= 2, 90)
        return {"pod": victima, "dejo_a_medias": len(suyas), "confirmadas_en_s": confirmadas}

    def muere_un_banco(self) -> dict:
        victimas = [p["metadata"]["name"] for p in pods(BANCO, VECINO)]
        for pod in victimas:
            matar(pod, VECINO)
        return {"pods": victimas, "completa_en_s": esperar("vuelve el banco", lambda: listos(BANCO, VECINO) >= 2, 90)}

    def muere_la_primaria(self) -> dict:
        antes = base()["currentPrimary"]
        matar(antes)
        relevo = esperar("otra instancia toma el mando", lambda: base()["currentPrimary"] != antes, 120, 0.5)
        completa = esperar("las tres instancias están sanas", base_completa, 240)
        return {"era": antes, "es": base()["currentPrimary"], "relevo_en_s": relevo,
                "completa_en_s": round(relevo + completa, 1)}

    def se_corta_el_camino_de_regreso(self) -> dict:
        """El banco sigue recibiendo y contestando 202. Lo único que falta es una regla de red que alguien borró."""
        kubectl("-n", CORTADO, "delete", "networkpolicy", "acusar-a-acuse")
        inicio = time.time()
        sono = esperar(f"suena «EntregaAtorada» de {CORTADO}", lambda: suena("EntregaAtorada", CORTADO), 180)
        bien, mal = (medir(
            f'sum(increase(acuse_envios_total{{canal="{CORTADO}", desenlace{es}"depositado"}}[{int(sono)}s]))',
            si_no_hay=0) for es in ("=", "!="))
        exigir(bien > 0, "del lado de quien manda, los envíos debían verse bien")

        codigo, plan = self.terraform("plan", "-detailed-exitcode", codigos=(0, 2))
        exigir(codigo == 2, "`terraform plan` no notó que falta la regla")
        cambios = [x.strip("# ").strip() for x in plan.splitlines() if x.lstrip().startswith("# ") and "will be" in x]
        exigir(len(cambios) == 1 and "acusar" in cambios[0], f"el plan debía señalar sólo la regla borrada: {cambios}")
        self.aplicar()
        al_corriente = esperar("se pone al corriente", lambda: (
            0 <= medir(f'max({MAS_VIEJA}{{canal="{CORTADO}"}})') < 15 and not suena("EntregaAtorada", CORTADO)), 180)

        vecino = medir(f'max(max_over_time({MAS_VIEJA}{{canal="{VECINO}"}}[{int(time.time() - inicio)}s]))')
        exigir(0 <= vecino < 60, f"el problema de {CORTADO} atrasó a {VECINO}: {vecino:.0f} s")
        return {
            "alarma_en_s": sono, "envios_que_se_vieron_bien": round(bien), "envios_que_se_vieron_mal": round(mal),
            "terraform_dijo": cambios[0], "al_corriente_en_s": al_corriente,
            "peor_espera_del_vecino_s": round(vecino, 1),
        }

    def llega_una_version_que_no_arranca(self) -> dict:
        """El arriendo no alcanza para el peor caso del lote: el proceso se niega a arrancar en vez de arriesgarse.

        Y ya había migrado la base, que es lo primero que hace una versión nueva. Al regresar, la anterior se queda con
        una base que no conoce, y tiene que poder con ella también en un pod que nazca después.
        """
        de_hoy = columna("select version_num from alembic_version")[0]
        psql("update alembic_version set version_num = 'de-la-version-nueva'")
        try:
            codigo, _ = self.aplicar("arriendo_s=5", "espera_despliegue_s=75", codigos=(0, 1))
            exigir(codigo == 1, "un despliegue que no arranca se dio por bueno")
            ultimo = json.loads(correr("helm", "-n", ACUSE, "history", "acuse", "-o", "json"))[-1]
            exigir("Rollback" in ultimo["description"], f"Helm no regresó a la anterior: {ultimo}")
            sanos = {canal: listos(f"acuse/canal={canal}") for canal in (CORTADO, VECINO)}
            exigir(min(sanos.values()) >= 2, f"la versión anterior dejó de atender: {sanos}")
            matar(pods(API)[0]["metadata"]["name"])
            nace = esperar("otra API de la versión anterior arranca con la base nueva", lambda: listos(API) >= 3, 90)
        finally:
            psql(f"update alembic_version set version_num = '{de_hoy}'")
        self.aplicar()
        return {"terraform_salio_con": codigo, "helm_dijo": ultimo["description"], "despachadores_sanos": sanos,
                "pod_nuevo_con_la_base_nueva_en_s": nace}

    def se_vacia_un_nodo(self) -> dict:
        """Mantenimiento, no accidente. El nodo de la primaria, porque es el caso difícil."""
        antes = base()["currentPrimary"]
        nodo, inicio = nodo_de(antes), time.monotonic()
        try:
            kubectl("drain", nodo, "--ignore-daemonsets", "--delete-emptydir-data", "--timeout=180s")
            vacio = round(time.monotonic() - inicio, 1)
            # El nodo puede quedar vacío medio segundo antes de que la otra instancia se anuncie como primaria.
            esperar("la primaria está en otro nodo", lambda: base()["currentPrimary"] != antes, 60, 0.5)
        finally:
            kubectl("uncordon", nodo)
        return {"nodo": nodo, "vacio_en_s": vacio, "era": antes, "es": base()["currentPrimary"],
                "completa_tras_devolverlo_en_s": esperar("las tres instancias están sanas", base_completa, 240)}

    def kubernetes_deja_de_contestar(self) -> dict:
        """Se congela su API 40 s, como cuando se actualiza o se reinicia. Ningún pago pasa por ella.

        El riesgo está en la base: una primaria que no alcanza a Kubernetes no sabe si se quedó sola, y para no aceptar
        escrituras de más se detiene, salvo que las otras instancias le contesten. Deben poder contestarle.
        """
        def reinicios() -> int:
            pod = json.loads(kubectl("-n", ACUSE, "get", "pod", primaria, "-o", "json"))
            return sum(c["restartCount"] for c in pod["status"]["containerStatuses"])

        def contesta() -> bool:
            return "ok" in kubectl("get", "--raw", "/readyz", "--request-timeout=3s", espera=5)

        primaria = base()["currentPrimary"]
        antes = reinicios()
        api = pods("component=kube-apiserver", "kube-system")[0]["metadata"]["name"]
        senal = avisarle_a(api, "kube-system")
        inicio = time.monotonic()
        senal("STOP")
        try:
            try:
                sigue = contesta()
            except TROPIEZOS:
                sigue = False
            exigir(not sigue, "la API de Kubernetes seguía contestando")
            time.sleep(max(0.0, 40 - (time.monotonic() - inicio)))
        finally:
            senal("CONT")
        congelada = round(time.monotonic() - inicio, 1)
        vuelve = esperar("Kubernetes vuelve a contestar", contesta, 90)
        esperar("las tres instancias están sanas", base_completa, 120)
        exigir((base()["currentPrimary"], reinicios()) == (primaria, antes), "la primaria se detuvo sin motivo")
        return {"sin_contestar_s": congelada, "volvio_en_s": vuelve, "la_primaria_sigue_siendo": primaria}

    # ----------------------------------------------------------------------------------------------------- cuentas

    def cerrar(self) -> dict:
        """La carga termina, la bandeja se vacía y cada quien entrega su cuenta."""
        assert self.carga is not None
        codigo = self.carga.wait(timeout=self.segundos + 300)
        abiertas = "select count(*) from salidas where abierta"
        vacia = esperar("la bandeja de salida se vacía", lambda: columna(abiertas) == ["0"], 300, 2)
        (self.salida / "acuse.csv").write_text(sql(CUENTA_ACUSE), encoding="utf-8")
        for banco in (CORTADO, VECINO):
            (self.salida / f"{banco}.csv").write_text(sql(CUENTA_BANCO, banco), encoding="utf-8")
        cuadre = subprocess.run([sys.executable, "-m", "laboratorio.cuadre", str(self.salida), "--control-negativo"])
        carga = self._leer("carga.json")
        with (self.salida / "cliente.csv").open(encoding="utf-8", newline="") as f:
            aceptados = [float(fila["aceptada"]) for fila in csv.DictReader(f) if fila["aceptada"]]
        self._lo_que_vio_el_cliente(carga.pop("mal_por_segundo"), aceptados)
        return {"cuadra": cuadre.returncode == 0, "carga_sin_contradicciones": codigo == 0,
                "bandeja_vacia_en_s": vacia, "cuadre": self._leer("cuadre.json"), "carga": carga}

    def _leer(self, nombre: str) -> dict:
        return json.loads((self.salida / nombre).read_text(encoding="utf-8"))

    def _lo_que_vio_el_cliente(self, mal_por_segundo: list[list[int]], aceptados: list[float]) -> None:
        """Cuenta cuándo se ACEPTÓ cada pago, no cuándo se pidió: uno que esperó cuatro segundos parecería uno que
        entró cuatro segundos antes, y la caída se vería más corta de lo que fue."""
        ratos = list(itertools.pairwise(sorted(aceptados)))
        for falla in self.fallas:
            fin = falla.segundo + falla.duro_s
            falla.peticiones_mal = sum(n for t, n in mal_por_segundo if falla.segundo <= t <= fin)
            falla.sin_aceptar_s = round(
                max((b - a for a, b in ratos if b > falla.segundo and a < fin), default=0.0), 1)

    def revisar_terraform(self) -> dict:
        """Después de todo: lo que corre es lo que está escrito, y las llaves están sólo donde deben."""
        codigo, plan = self.terraform("plan", "-detailed-exitcode", codigos=(0, 2))
        textos = [p.read_text(encoding="utf-8", errors="replace")
                  for p in Path(self.pila).rglob("*") if p.is_file() and "tfstate" in p.name]
        llaves = json.loads(os.environ["TF_VAR_llaves_acuses"])
        todas = [*llaves.values(), *json.loads(os.environ["TF_VAR_llaves_clientes"]).values()]
        return {
            "sin_diferencias": codigo == 0, "diferencias": "" if codigo == 0 else plan[-1500:],
            "archivos_de_estado": len(textos),
            # Para saber que la búsqueda sí encuentra lo que busca: el nombre del secreto está; su valor, no.
            "el_nombre_del_secreto_esta": any("llaves-acuses" in t for t in textos),
            "alguna_llave_esta": any(llave in t for t in textos for llave in todas),
            "cada_banco_tiene_solo_la_suya": all(
                list(secreto("llave-acuses", banco).values()) == [llave] for banco, llave in llaves.items()),
        }

    def revisar_helm(self) -> dict:
        """Terraform sabe qué chart instaló, no qué objetos hay adentro. Aquí se compara lo que el chart pidió contra lo
        que corre, y se comprueba que un cambio hecho a mano sí se note."""
        def diferencias() -> str:
            pedido = correr("helm", "-n", ACUSE, "get", "manifest", "acuse")
            r = subprocess.run(["kubectl", "-n", ACUSE, "diff", "--server-side", "--force-conflicts", "-f", "-"],
                               input=pedido, capture_output=True, text=True, timeout=60)
            exigir(r.returncode in (0, 1), f"kubectl diff salió con {r.returncode}: {r.stderr[-800:]}")
            return r.stdout

        al_final = diferencias()
        kubectl("-n", ACUSE, "scale", "deployment/acuse-api", "--replicas=4")
        try:
            con_un_cambio = diferencias()
            codigo, _ = self.terraform("plan", "-detailed-exitcode", codigos=(0, 2))
        finally:
            kubectl("-n", ACUSE, "scale", "deployment/acuse-api", "--replicas=3")
        return {"sin_diferencias": not al_final, "diferencias": al_final[-1500:],
                "un_cambio_a_mano_se_nota": "replicas: 4" in con_un_cambio, "terraform_lo_nota": codigo == 2}

    def objetivos(self) -> dict:
        """Sobre las cuentas y no sobre los contadores: lo que un pod contó y nadie leyó antes de que muriera se pierde
        con él. Para avisar da igual; para decir «se cumplió», no."""
        cuadre, carga = self._leer("cuadre.json"), self._leer("carga.json")
        mal = sum(n for respuesta, n in carga["respuestas"].items() if respuesta not in BUENAS)
        return {
            "aceptar": {"meta": 0.995, "logrado": 1 - mal / carga["intentos"]},
            "confirmar": {"meta": 0.99, "logrado": cuadre["confirmadas_a_tiempo"] / cuadre["aceptados"]},
        }

    def series(self) -> dict:
        """La edad y, para comparar, tres señales que cualquiera vigilaría en su lugar."""
        envios = 'sum by (canal) (rate(acuse_envios_total{desenlace%s"depositado"}[30s]))'
        tardanza = "sum by (canal, le) (rate(acuse_confirmacion_segundos_bucket[1m]))"
        return {nombre: historia(consulta, self.arranque, time.time()) for nombre, consulta in {
            "edad_s": f"max by (canal) ({MAS_VIEJA})",
            "envios_bien_por_s": envios % "=",
            "envios_mal_por_s": envios % "!=",
            # Sólo cuenta lo que sí se confirmó: lo atorado no aparece aquí hasta que deja de estarlo.
            "confirmacion_p99_s": f"histogram_quantile(0.99, {tardanza})",
            # Uno o cero mientras alguna réplica conteste; sin lecturas, las medidas se quedaron calladas.
            "libro_legible": "max(acuse_libro_legible)",
            "alarmas": 'max by (alertname, canal) (ALERTS{alertstate="firing"})',
        }.items()}


def origen() -> dict:
    """De dónde salió esta evidencia, para poder ir a verla."""
    e = os.environ
    corrida = "/".join((e["GITHUB_SERVER_URL"], e["GITHUB_REPOSITORY"], "actions/runs", e["GITHUB_RUN_ID"])
                       ) if "GITHUB_RUN_ID" in e else ""
    return {"fecha": time.strftime("%Y-%m-%d", time.gmtime()), "corrida": corrida}


def _pesos(sumas: dict[str, int]) -> str:
    return ", ".join(f"{quien} ${centavos / 100:,.2f}" for quien, centavos in sumas.items()) or "nada"


def resumen(e: dict) -> str:
    cuentas, tf, helm, metas, conf = (e[k] for k in ("cuentas", "terraform", "helm", "objetivos", "configuracion"))
    c, carga = cuentas["cuadre"], cuentas["carga"]
    de_donde = e["origen"]["fecha"] + (f" ([bitácora]({e['origen']['corrida']}))" if e["origen"]["corrida"] else "")
    lineas = [
        f"# {len(e['fallas'])} fallas con carga encima", "",
        f"Corrida del {de_donde}: {conf['por_segundo']:g} pagos por segundo durante {conf['segundos'] / 60:.0f} "
        "minutos.", "",
        f"**{'Cuadra' if cuentas['cuadra'] else 'NO CUADRA'}**: {c['aceptados']:,} pagos aceptados y "
        f"{c['abonados']:,} abonados ({_pesos(c['centavos_por_banco_y_moneda'])}).", "",
        f"- Un emisor que se conforma con «me contestó que sí» habría perdido "
        f"**{c['se_habrian_perdido_sin_acuse']:,}** ({_pesos(c['centavos_que_se_habrian_perdido'])}).",
        f"- Llegaron más de una vez y se abonaron una: **{c['llegaron_mas_de_una_vez']:,}**.",
        f"- El cliente hizo {carga['intentos']:,} peticiones: {carga['respuestas']}.",
        f"- Tardaron en aceptarse, desde la hora en que tocaba pedirlos (ms): {carga['demora_ms']}.",
        f"- Tardaron en confirmarse (s): {c['demora_s']}.",
        f"- Objetivos, con todo y fallas: aceptar {metas['aceptar']['logrado']:.3%} (meta 99.5 %); confirmar en "
        f"{c['a_tiempo_s']} s {metas['confirmar']['logrado']:.3%} (meta 99 %). Son metas de un mes; "
        f"{len(e['fallas'])} fallas en {conf['segundos'] / 60:.0f} minutos las rompen, y para eso está la alarma de "
        "presupuesto.",
        f"- Terraform al final: {'sin diferencias' if tf['sin_diferencias'] else '**CON DIFERENCIAS**'}; "
        f"{'**HAY LLAVES**' if tf['alguna_llave_esta'] else 'ninguna llave'} en su estado. Cada banco tiene "
        f"{'sólo su llave' if tf['cada_banco_tiene_solo_la_suya'] else '**MÁS QUE SU LLAVE**'}.",
        f"- El chart al final: {'sin diferencias' if helm['sin_diferencias'] else '**CON DIFERENCIAS**'}. Un cambio a "
        f"mano adentro {'se nota' if helm['un_cambio_a_mano_se_nota'] else '**NO se nota**'} con `kubectl diff` y "
        f"{'también' if helm['terraform_lo_nota'] else 'no'} con `terraform plan`.", "",
        "| Segundo | Falla | Qué debía pasar | ¿Pasó? | Peticiones con error | Sin aceptar nada (s) | Medido |",
        "|---:|---|---|---|---:|---:|---|",
    ]
    for f in e["fallas"]:
        medido = ("; ".join(f"{k}: {v}" for k, v in f["medido"].items()) or f["motivo"]).replace("|", "/")
        lineas.append(
            f"| {f['segundo']:.0f} | {f['nombre']} | {f['se_esperaba']} | {'sí' if f['cumplio'] else '**no**'} "
            f"| {f['peticiones_mal']} | {f['sin_aceptar_s']} | {medido} |")
    notadas = ", ".join(f"{k}: {'se notó' if v else '**NO**'}" for k, v in c["control_negativo"].items())
    cuantas = len(c["control_negativo"])
    lineas += ["", f"El cuadre se prueba a sí mismo con {cuantas} copias descompuestas de las cuentas. {notadas}.", ""]
    return "\n".join(lineas)


def problemas(e: dict) -> list[str]:
    cuentas, tf, helm = e["cuentas"], e["terraform"], e["helm"]
    return [
        *(f"{f['nombre']}: {f['motivo']}" for f in e["fallas"] if not f["cumplio"]),
        *(f"{f['nombre']}: ya no había carga" for f in e["fallas"] if not f["con_carga"]),
        *(f"{f['nombre']}: {f['sin_aceptar_s']} s sin aceptar un pago, y el tope son {f['tope_sin_aceptar_s']:g}"
          for f in e["fallas"] if f["sin_aceptar_s"] > f["tope_sin_aceptar_s"]),
        *(que for esta_mal, que in (
            (not cuentas["cuadra"], "las cuentas no cuadran"),
            (not cuentas["carga_sin_contradicciones"], "el servicio se contradijo ante el cliente"),
            (not tf["sin_diferencias"], "quedaron diferencias entre lo escrito y lo que corre"),
            (tf["alguna_llave_esta"], "una llave quedó en el estado de Terraform"),
            (not tf["el_nombre_del_secreto_esta"], "la búsqueda de las llaves no halla ni el nombre del secreto"),
            (not tf["cada_banco_tiene_solo_la_suya"], "un banco tiene una llave que no es la suya"),
            (not helm["sin_diferencias"], "lo que corre no es lo que pidió el chart"),
            (not helm["un_cambio_a_mano_se_nota"], "la comparación con el chart no nota un cambio hecho a mano"),
        ) if esta_mal),
    ]


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--pila", default="plataforma/servicios")
    a.add_argument("--salida", type=Path, required=True)
    a.add_argument("--por-segundo", type=float, default=40)
    a.add_argument("--segundos", type=int, default=900)
    o = a.parse_args()
    o.salida.mkdir(parents=True, exist_ok=True)
    lab = Laboratorio(o.pila, o.salida, o.por_segundo, o.segundos)

    lab.empezar()
    time.sleep(20)
    for nombre, se_esperaba, paso, *tope_y_calma in (
        ("Muere una réplica de la API", "Las otras dos siguen aceptando", lab.muere_una_api),
        ("Muere un despachador con envíos a medias", "Al vencerse su turno, otro los termina",
         lab.muere_un_despachador),
        ("Muere el banco con pagos en memoria", "Ya había dicho que sí; sin acuse, se le mandan otra vez",
         lab.muere_un_banco),
        # La que sigue se compara contra lo normal, y las medidas de un minuto tardan en olvidar ésta.
        ("Muere la base primaria", "Otra toma el mando con todo lo aceptado", lab.muere_la_primaria, 45, 90),
        ("Alguien borra a mano una regla de red",
         "Los envíos se ven bien y aun así suena; Terraform dice qué falta y lo repone; el otro banco ni se entera",
         lab.se_corta_el_camino_de_regreso),
        ("Se despliega una versión que no arranca",
         "No llega a atender a nadie y Helm regresa a la anterior, que puede con la base que dejó la nueva",
         lab.llega_una_version_que_no_arranca),
        ("Se vacía el nodo de la base primaria", "Entrega el mando antes de irse", lab.se_vacia_un_nodo, 20),
        ("Kubernetes deja de contestar", "Los pagos no pasan por él: nada se detiene, tampoco la base",
         lab.kubernetes_deja_de_contestar),
    ):
        lab.provocar(nombre, se_esperaba, paso, *tope_y_calma)

    evidencia = {
        "origen": origen(), "configuracion": {"por_segundo": o.por_segundo, "segundos": o.segundos},
        "cuentas": lab.cerrar(), "terraform": lab.revisar_terraform(), "helm": lab.revisar_helm(),
        "objetivos": lab.objetivos(),
        "fallas": [asdict(f) for f in lab.fallas],
    }
    (o.salida / "evidencia.json").write_text(json.dumps(evidencia, ensure_ascii=False, indent=1), encoding="utf-8")
    (o.salida / "series.json").write_text(
        json.dumps(lab.series(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    texto = resumen(evidencia)
    (o.salida / "resumen.md").write_text(texto, encoding="utf-8")
    print(texto)
    for problema in (malos := problemas(evidencia)):
        print(f"::error::{problema}" if os.environ.get("CI") else f"✗ {problema}", file=sys.stderr)
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main())
