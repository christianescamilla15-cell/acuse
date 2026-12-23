# Runbook · Acuse

## Dónde corre

Hay dos cosas que operar, y no se parecen:

- **La demo**: una imagen, un contenedor, SQLite. Es lo que describen «Arrancar», «Revertir» y «Diagnóstico».
- **El servicio**: varias réplicas sobre Kubernetes y PostgreSQL. Es lo que describe «El servicio en Kubernetes».

**Ninguna de las dos está publicada en la nube.** El CI construye y arranca la demo en cada cambio (job `imagen`), y
levanta el servicio completo en un clúster que se crea y se tira en la misma corrida (`plataforma.yml`).

## Arrancar la demo

```bash
docker build -t acuse:$(git rev-parse --short HEAD) .
docker run -d --name acuse -p 8000:8000 acuse:$(git rev-parse --short HEAD)
herramientas/humo.sh http://localhost:8000          # debe terminar en «humo: todo responde»
```

Por omisión la base vive en memoria: cada arranque siembra el mismo escenario (30 entregas, dos corridas). Para
conservar el histórico entre reinicios, apunta `ACUSE_BD` a un archivo que el usuario `acuse` (UID 10001) pueda
escribir, por ejemplo `-e ACUSE_BD=sqlite+pysqlite:////tmp/acuse.db` (sobrevive a `docker restart`, no a
`docker rm`) o un directorio montado con dueño 10001.

## Revertir la demo (ensayado el 2026-11-24)

1. `docker rm -f acuse`
2. `docker run -d --name acuse -p 8000:8000 acuse:<sha anterior>` — cada imagen se etiqueta con su commit.
3. `herramientas/humo.sh http://localhost:8000`

Ensayo del 2026-11-24 en local: imagen de esta rama → humo verde; reversa a `acuse:3bce497` (versión 0.1.0, antes
del programa de calidad) → humo verde salvo **una** comprobación esperada (`GET /api/reiniciar → 404`, el defecto
del tablero que tapaba la API, corregido en 0.2.0); vuelta a la imagen de esta rama → humo verde.

Con `ACUSE_BD` en archivo: el esquema se crea con `create_all` y **no hay migraciones** ([ADR 0006](docs/adr/0006-sqlite-como-persistencia.md)).
Entre 0.1.0 y 0.2.0 el esquema no cambió, así que la reversa puede reutilizar el archivo. Si una versión futura
cambia columnas, la reversa debe usar una copia del archivo anterior al cambio.

## Diagnóstico de la demo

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

Cómo se levanta desde cero: [plataforma/README.md](plataforma/README.md). Todo lo de aquí se ejercita en cada corrida del
laboratorio, con carga encima.

```bash
# La primaria de hoy. Cambia sola; no la escribas a mano.
primaria() { kubectl -n acuse get cluster acuse-bd -o jsonpath='{.status.currentPrimary}'; }
consulta() { kubectl -n acuse exec "$(primaria)" -c postgres -- psql app -c "$1"; }

# Lo que falta por confirmar, de lo más viejo a lo más nuevo.
consulta "select e.id, e.canal, e.estado, e.intentos, s.aceptada_en, e.detalle
          from salidas s join entregas e on e.id = s.entrega_id
          where s.abierta order by s.aceptada_en limit 10"
```

`GET /v1/entregas/{id}` cuenta la historia completa de cualquiera de ellas.

**Nunca hace falta «reprocesar» a mano.** Lo pendiente se vuelve a mandar solo, con la misma clave, y el receptor la
reconoce. Lo que hay que arreglar es la causa.

## Operación normal

| Qué | Cómo | Qué esperar |
|---|---|---|
| Versión nueva | `terraform apply -var version_acuse=<sha>` | Primero la migración, después los pods de uno en uno. Si no queda sana a tiempo, Helm regresa sola a la anterior |
| Regresar a la anterior | `terraform apply -var version_acuse=<sha anterior>` | Las migraciones sólo agregan: la versión anterior funciona con la base de la nueva |
| Vaciar un nodo | `kubectl drain <nodo> --ignore-daemonsets --delete-emptydir-data` | Si ahí vive la primaria, el operador pasa el mando a otra antes de dejarla ir |
| Rotar la llave de los acuses | Nueva `llave_acuses` y `revision_llave` + 1 | Mientras cambian los dos lados, algunos acuses reciben 401 y el banco los repite. No se pierde nada |
| ¿Alguien cambió algo a mano? | `terraform plan -detailed-exitcode` | 0 = nada; 2 = hay diferencias, y las dice; `apply` lo regresa a como está escrito |

## Entrega atorada

Algo aceptado lleva más de un minuto sin que su receptor lo confirme. Mira la historia de la más vieja y decide:

| La historia dice | Casi siempre es | Qué hacer |
|---|---|---|
| `enviado` varias veces y ningún `acusado` | El receptor contesta que sí y su confirmación no regresa | `terraform plan`: ¿falta la regla de red `acusar-a-acuse` de ese banco? Si no, ¿sube `acuse_acuses_total{respuesta="firma_invalida"}`? Entonces es la llave. Si tampoco, está atrasado: hay que hablarle |
| `fallido` | El receptor no contesta o contesta con error | El detalle trae el código. No hay nada que hacer de este lado: se reintenta cada vez más espaciado |
| Nada nuevo desde `aceptado` | No hay despachadores de ese canal, o no alcanzan la base | `kubectl -n acuse get pods -l acuse/canal=<canal>` y `acuse_despachador_tropiezos_total` |

## Huella distinta

El receptor confirmó una entrega, pero la huella de lo que guardó no es la de lo que se le mandó. **No se da por
entregada** y se sigue mandando. Compara su registro contra `GET /v1/entregas/{id}`: importe, moneda y referencia. Las
causas posibles son pocas: redondeó, truncó la referencia, o ya había usado esa clave para otra cosa. Se corrige del
lado del receptor.

## No se puede leer lo pendiente

Ninguna réplica pudo consultar la base en el último minuto, o ninguna publica medidas. No significa que algo se haya
perdido: significa que las otras alarmas no pueden avisar.

1. `kubectl -n acuse get cluster acuse-bd` — ¿hay primaria? Un relevo tarda segundos, no minutos.
2. `kubectl -n acuse get pods` — con menos de dos instancias sanas la base **se niega a escribir** a propósito: aceptar
   con una sola copia sería prometer algo que un nodo descompuesto puede borrar.
3. Mientras tanto la API contesta 503 y pide repetir con la misma clave. Eso es seguro.

## Entregas apartadas

El receptor contestó que así nunca las va a aceptar (un 4xx). Reintentarlas solas sería insistir en un error.

1. `consulta "select id, canal, detalle from entregas where id in (select entrega_id from salidas where abierta and proximo_intento is null)"`
2. Arregla la causa con el receptor.
3. Reábrela con tu nombre, que queda en su historia:
   `curl -X POST …/v1/entregas/<id>/reintento -H 'Content-Type: application/json' -d '{"actor": "<quién>"}'`

## Presupuesto de errores

Los objetivos y por qué se miden así: [ADR 0009](docs/adr/0009-objetivos-y-alarmas.md). Las que dicen «Rápido» gastan en
una hora lo que debería durar más de un día: se atienden ahora. Las «Lento», hoy.

- **Aceptar**: se está contestando 5xx. Empieza por «No se puede leer lo pendiente»: casi siempre es la base.
- **Confirmar**: lo aceptado tarda más de 30 s en confirmarse. Empieza por «Entrega atorada».
