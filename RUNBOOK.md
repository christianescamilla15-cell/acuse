# Runbook · Acuse

## Dónde corre

Hay tres cosas que operar, y no se parecen:

- **La demo publicada** (`demo/`): una página estática en [ch-demo-acuse.vercel.app](https://ch-demo-acuse.vercel.app).
- **El tablero** del modelo: una imagen, un contenedor, SQLite. No está publicado: corre en la máquina de quien lo prueba.
- **El servicio**: varias réplicas sobre Kubernetes y PostgreSQL. No corre en ninguna nube: el CI lo levanta completo en un
  clúster que se crea y se tira en la misma corrida (`plataforma.yml`).

## La demo publicada

`demo/historias.json` lo graba el servicio: 144 historias con cada emisor. Si un cambio lo mueve, `tests/test_demo.py`
falla. Revisa por qué cambió y vuelve a grabarlo:

```bash
ACUSE_REGENERAR_DEMO=1 pytest tests/test_demo.py; pytest tests/test_demo.py
python3 -m http.server 8080 --directory demo         # y ábrela en http://127.0.0.1:8080
```

Se publica desde `demo/`, primero como vista previa: `vercel deploy --yes`, se revisa la dirección que da y
`vercel promote <esa dirección>`. Para regresar a la anterior, `vercel rollback`. No tiene base ni secretos: lo único que
puede salir mal es enseñar algo viejo.

## Arrancar el tablero

```bash
docker build -t acuse:$(git rev-parse --short HEAD) .
docker run -d --name acuse -p 8000:8000 acuse:$(git rev-parse --short HEAD)
herramientas/humo.sh http://localhost:8000          # debe terminar en «humo: todo responde»
```

Por omisión la base vive en memoria: cada arranque siembra el mismo escenario (30 entregas, dos corridas). Para
conservar el histórico entre reinicios, apunta `ACUSE_BD` a un archivo que el usuario `acuse` (UID 10001) pueda
escribir, por ejemplo `-e ACUSE_BD=sqlite+pysqlite:////tmp/acuse.db` (sobrevive a `docker restart`, no a
`docker rm`) o un directorio montado con dueño 10001.

## Revertir el tablero (ensayado el 2026-11-24)

1. `docker rm -f acuse`
2. `docker run -d --name acuse -p 8000:8000 acuse:<sha anterior>` — cada imagen se etiqueta con su commit.
3. `herramientas/humo.sh http://localhost:8000`

Ensayo del 2026-11-24 en local: imagen de esta rama → humo verde; reversa a `acuse:3bce497` (versión 0.1.0, antes
del programa de calidad) → humo verde salvo **una** comprobación esperada (`GET /api/reiniciar → 404`, el defecto
del tablero que tapaba la API, corregido en 0.2.0); vuelta a la imagen de esta rama → humo verde.

Con `ACUSE_BD` en archivo: el esquema se crea con `create_all` y **no hay migraciones** ([ADR 0006](docs/adr/0006-sqlite-como-persistencia.md)).
Entre 0.1.0 y 0.2.0 el esquema no cambió, así que la reversa puede reutilizar el archivo. Si una versión futura
cambia columnas, la reversa debe usar una copia del archivo anterior al cambio.

## Diagnóstico del tablero

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| El tablero arranca siempre con las mismas 30 entregas | Base en memoria (por diseño) | Usar `ACUSE_BD` en archivo si se quiere conservar el histórico |
| Con `ACUSE_BD` el contenedor no arranca: `unable to open database file` | El usuario `acuse` (UID 10001) no puede escribir en la ruta | Usar `/tmp/…` o montar un directorio con dueño 10001 |
| `/health` verde pero la brecha no baja | Nadie está consumiendo (por diseño: sólo el acuse del receptor la cierra) | Ver `/api/brechas`; consumir con `/api/simular/consumir` |
| Una corrida terminó `SIN_INSUMO` | No hubo trabajos nuevos (o todos eran duplicados vivos) | Revisar quién produce el insumo; no es un éxito |
| Entregas `RECHAZADO` con canal nulo | Ningún `ReglaRuteo` casa con sus atributos | Declarar la regla que falta (ADR 0003); nunca un canal por omisión |
| `GET` a un endpoint devuelve 405 | El endpoint es `POST` (el tablero ya no tapa la API) | Usar el método del contrato `docs/api/openapi.json` |
| 422 con un cuerpo que «antes funcionaba» | Las peticiones son estrictas desde 0.2.0 (`0` no es booleano, `false` no es entero) | Enviar los tipos del contrato |
| El contenedor queda `unhealthy` | El tablero (`/`) no responde en 2 s | `docker logs acuse`; `herramientas/humo.sh` dice qué parte falla |

---

# El servicio en Kubernetes

Cómo se levanta desde cero: [plataforma/README.md](plataforma/README.md). Cada corrida del laboratorio ejercita, con carga
encima, vaciar un nodo, una versión que no arranca y el regreso de Helm, una regla de red borrada y la alarma de entrega
atorada. Lo demás (rotar llaves, cambiar de versión con otra imagen, reabrir o cerrar una apartada) está probado por
piezas, no ahí.

```bash
# La primaria de hoy. Cambia sola; no la escribas a mano.
primaria() { kubectl -n acuse get cluster acuse-bd -o jsonpath='{.status.currentPrimary}'; }
consulta() { kubectl -n acuse exec "$(primaria)" -c postgres -- psql app -c "$1"; }

# Lo que falta por confirmar, de lo más viejo a lo más nuevo. Sin proximo_intento está apartada: espera a una persona.
consulta "select e.id, e.canal, e.estado, e.intentos, s.aceptada_en, s.proximo_intento, e.detalle
          from salidas s join entregas e on e.id = s.entrega_id
          where s.abierta order by s.aceptada_en limit 10"

# Pregunta y ordena como operación. La llave sale del secreto y no se escribe en ningún archivo.
API=http://localhost:30080
operacion() {   # operacion <método> <ruta> [cuerpo]
  local hora firma
  hora=$(date +%s)
  firma=$(printf '%s.%s\n%s\n\n%s' "$hora" "$1" "$2" "${3-}" |
    LLAVE=$(kubectl -n acuse get secret llaves-clientes -o jsonpath='{.data.operacion}' | base64 -d | head -n 1) \
    python3 -c 'import hashlib, hmac, os, sys
print(hmac.new(os.environb[b"LLAVE"], sys.stdin.buffer.read(), hashlib.sha256).hexdigest())')
  curl -sS -X "$1" "$API$2" -H 'Content-Type: application/json' \
    -H 'Acuse-Cliente: operacion' -H "Acuse-Firma: t=$hora,v1=$firma" --data-raw "${3-}"
}
```

`operacion GET /v1/entregas/<id>` cuenta la historia completa de cualquiera de ellas.

**No hace falta «reprocesar» a mano.** Lo pendiente se vuelve a mandar solo, con la misma clave, y el receptor la
reconoce. Lo que hay que arreglar es la causa. La excepción son las [entregas apartadas](#entregas-apartadas).

## Operación normal

| Qué | Cómo | Qué esperar |
|---|---|---|
| Versión nueva | `terraform apply -var version_acuse=<sha>` | Primero la migración, después los pods de uno en uno. Si no queda sana a tiempo, Helm regresa sola a la anterior |
| Regresar a la anterior | `terraform apply -var version_acuse=<sha anterior>` | Las migraciones sólo agregan: la versión anterior reconoce que la base va adelante de ella y la usa así, sin regresarla |
| Vaciar un nodo | `kubectl drain <nodo> --ignore-daemonsets --delete-emptydir-data` | Si ahí vive la primaria, el operador pasa el mando a otra antes de dejarla ir |
| Rotar la llave de un banco | Su llave nueva en `llaves_acuses` y `revision_llaves` + 1 | Mientras cambian los dos lados, algunos acuses reciben 401 y el banco los repite. No se pierde nada |
| Rotar la llave de un cliente, o la de `operacion` | 1) En `llaves_clientes`, la vieja y la nueva separadas por `\n`, y `revision_llaves` + 1. 2) El cliente empieza a firmar con la nueva. 3) Se quita la vieja y otra vez + 1 | Nadie recibe un 401 |
| Agregar un cliente | Su nombre y su llave en `llaves_clientes`, y `revision_llaves` + 1 | Hasta que quede, recibe 401 `no_identificado` |
| Pasar a la versión que pide firma a los clientes | Primero firman ellos; después `terraform apply` con la versión nueva | La anterior ignora los encabezados. Al revés, reciben 401 hasta que firmen, y repiten con la misma clave |
| ¿Alguien cambió a mano la red, un espacio o una cuota? | `terraform plan -detailed-exitcode` | 0 = nada; 2 = hay diferencias, y las dice; `apply` lo regresa a como está escrito |
| ¿Y algo de adentro del chart (réplicas, imagen, variables)? | `helm -n acuse get manifest acuse \| kubectl -n acuse diff --server-side --force-conflicts -f -` | Terraform **no** lo ve: sólo sabe qué chart instaló. Sin salida = nada. Lo que salga se deshace como se hizo y se vuelve a comparar |

## Entrega atorada

Algo aceptado lleva más de un minuto sin que su receptor lo confirme. Mira la historia de la más vieja y decide:

| La historia dice | Casi siempre es | Qué hacer |
|---|---|---|
| `enviado` varias veces y ningún `acusado` | El receptor contesta que sí y su confirmación no regresa | `terraform plan`: ¿falta la regla de red `acusar-a-acuse` de ese banco? Si no, ¿sube `acuse_acuses_total{respuesta="firma_invalida"}`? Entonces es la llave. Si tampoco, está atrasado: hay que hablarle |
| `fallido` con 401, 403, 404 o una redirección | Cambió la puerta del receptor: su dirección o quién puede entrar | Confirmarlo con él y corregir su dirección en `rutas`. Lo pendiente sale solo |
| `fallido` por otra cosa | El receptor no contesta o contesta con error | No hay nada que hacer de este lado: se reintenta cada vez más espaciado |
| Se manda y se vuelve a mandar, y sube `acuse_arriendos_perdidos_total` | Un lote tarda más que su arriendo y lo toma otro a la mitad | Subir `arriendo_s`. El servicio lo comprueba al arrancar, así que algo lo está congelando: ver la CPU del nodo |
| Nada nuevo desde `aceptado` | No hay despachadores de ese canal, o no alcanzan la base | `kubectl -n acuse get pods -l acuse/canal=<canal>` y `acuse_despachador_tropiezos_total` |

## Huella distinta

El receptor confirmó una entrega, pero la huella de lo que guardó no es la de lo que se le mandó. **No se da por
entregada** y se sigue mandando. Compara su registro contra `operacion GET /v1/entregas/<id>`: importe, moneda y
referencia. Las causas posibles son pocas: redondeó, truncó la referencia, o ya había usado esa clave para otra cosa. Se
corrige del lado del receptor.

## No se puede leer lo pendiente

Ninguna réplica pudo consultar la base en el último minuto, o ninguna publica medidas. No significa que algo se haya
perdido: significa que las otras alarmas no pueden avisar.

1. `kubectl -n acuse get cluster acuse-bd` — ¿hay primaria? Un relevo tarda segundos, no minutos.
2. `kubectl -n acuse get pods` — con menos de dos instancias sanas la base **se niega a escribir** a propósito: aceptar
   con una sola copia sería prometer algo que un nodo descompuesto puede borrar.
3. Mientras tanto la API contesta 503 y pide repetir con la misma clave. Eso es seguro. Si lo que falta es la segunda
   copia, las primeras doce peticiones de cada réplica no reciben ni eso: se quedan esperándola hasta que el cliente se
   cansa. También a ésas les sirve repetir.

## Entregas apartadas

El receptor contestó que así nunca las va a aceptar (400, 413, 415 o 422). Reintentarlas solas sería insistir en un error.

1. `consulta "select id, canal, detalle from entregas where id in (select entrega_id from salidas where abierta and proximo_intento is null)"`
2. Arregla la causa con el receptor.
3. Reábrela con tu nombre, que queda en su historia:
   `operacion POST /v1/entregas/<id>/reintento '{"actor": "<quién>"}'`
4. Si no se va a mandar (la cuenta se canceló, se pagó por otro lado), ciérrala y di por qué. No la da por entregada:
   `operacion POST /v1/entregas/<id>/cierre '{"actor": "<quién>", "motivo": "<por qué>"}'`

Si el receptor la confirma después de cerrada, pasa a `ACUSADO` y su detalle lo advierte: revisa que no se haya pagado por
los dos lados.

## Presupuesto de errores

Los objetivos y por qué se miden así: [ADR 0009](docs/adr/0009-objetivos-y-alarmas.md). Las que dicen «Rápido» gastan en
una hora lo que debería durar más de medio día (14.4 horas): se atienden ahora. Las «Lento», hoy.

- **Aceptar**: se está contestando 5xx. Empieza por «No se puede leer lo pendiente»: casi siempre es la base.
- **Confirmar**: lo aceptado tarda más de 30 s en confirmarse. Empieza por «Entrega atorada».

## La base en AWS

Sólo aplica si se usa `plataforma/aws` (ADR 0013). Las alarmas llegan por correo y ninguna pierde pagos por sí sola: lo
aceptado ya está escrito en dos zonas.

| Alarma | Qué mirar | Qué hacer |
|---|---|---|
| `base-sin-disco` | Si creció de golpe o poco a poco: `SELECT pg_size_pretty(pg_database_size('acuse'))` | El disco crece solo hasta cinco veces el inicial. Si ya llegó al tope, subir `disco_bd_gb` y aplicar |
| `base-sin-memoria` | Conexiones abiertas: `SELECT state, count(*) FROM pg_stat_activity GROUP BY 1` | Bajar `despachador.hilos`. Si ya es la carga de siempre, subir `clase_bd` en la ventana del domingo |
| `base-disco-lento` | Si coincide con un respaldo o con un relevo de zona | Esperar a que termine. Si dura más de media hora, ver las consultas de más de un segundo en la bitácora |

Las tres suenan también cuando la base deja de medirse. En ese caso, lo primero es ver si está cambiando de zona: tarda
uno o dos minutos, y mientras tanto el servicio contesta 503 y no acepta nada que no pueda guardar.

**Regresar en el tiempo.** Se restaura en una base **nueva**, nunca encima: así lo que hay sigue ahí si la hora elegida
estaba mal. Después se compara lo aceptado contra las cuentas de los bancos (`laboratorio/cuadre.py` tiene las consultas)
antes de mandar a nadie a la nueva.
