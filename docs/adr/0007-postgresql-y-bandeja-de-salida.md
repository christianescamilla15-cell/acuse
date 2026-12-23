# ADR 0007 · El servicio: PostgreSQL y bandeja de salida

- Estado: aceptada · Fecha: 2026-12-23 · No reemplaza a la [0006](0006-sqlite-como-persistencia.md): la demo sigue en
  SQLite; esto es para el servicio (`acuse/servicio/`).

## Contexto
La demo prueba el modelo en un proceso y con memoria. Un servicio que acepta pagos ajenos tiene otra obligación: después
de contestar «aceptado» no lo puede perder, aunque en ese mismo instante se muera el proceso, el nodo o la base.

El error clásico es guardar el pago en la base y avisar a una cola que hay que mandarlo. Son dos escrituras en dos
sistemas. Entre una y otra cabe una muerte, y lo que queda es un pago aceptado que nadie va a mandar.

## Decisión
- **Una transacción.** Se guardan juntos la entrega y su pendiente (`salidas`), y sólo después se contesta 202. No hay
  cola aparte: lo que falta por hacer es una consulta a la misma base (`FOR UPDATE SKIP LOCKED`, sobre un índice que
  sólo contiene lo abierto).
- **Un 202 está escrito en dos nodos.** Tres instancias; cada confirmación espera a una réplica (`dataDurability:
  required`) y sólo asume el mando una instancia que demuestre tener todo lo confirmado (`failoverQuorum`).
- **Cualquier otra respuesta es «no sé».** Un 503 o un silencio no dicen que no quedó. Por eso el cliente manda una
  clave por trabajo: repetir la petición con la misma siempre es seguro. Lo garantiza un índice único, no el código. Y
  el «ya la tenía» promete lo mismo que el primer «aceptado»: también espera a la réplica.
- **Las migraciones sólo agregan.** Durante un despliegue conviven dos versiones sobre la misma base, y si hay que
  regresar, la anterior se queda con la base que dejó la nueva. Por eso una versión que encuentra una base más adelantada
  que ella la da por buena.

## Qué se descartó
- **Un broker (Kafka, SQS, RabbitMQ).** Resuelve repartir mucho volumen, no el hueco entre las dos escrituras: haría
  falta esta misma bandeja para alimentarlo. Con esta carga sobra; el día que haga falta, entra *detrás* de la bandeja y
  no en su lugar.
- **Confirmar sin réplica cuando no hay ninguna** (`preferred`). Se ve mejor en disponibilidad y cambia lo que significa
  «aceptado» justo el día malo.

## Consecuencias
- Con menos de dos instancias sanas **no se acepta nada**. Es a propósito, y está en el RUNBOOK.
- Cada aceptación cuesta un viaje a otra réplica. La demora medida, con fallas y todo, está en la
  [evidencia](../evidencia/README.md).
- Si la primaria se muere sin despedirse, la réplica espera 15 segundos antes de tomar el mando. Es lo que tarda en
  vencer el turno de la otra (`primaryLease`), y es lo que impide que haya dos a la vez. Se puede acortar, pero entonces
  bastaría un rato lento de la API de Kubernetes para tirar una primaria sana. Cuando el cambio es ordenado, como al
  vaciar un nodo, la primaria entrega su turno y no hay espera.
- Ese turno tiene otra cara: una primaria que no alcanza a Kubernetes no sabe si ya eligieron a otra, y a los 10 segundos
  se detiene, salvo que las demás instancias le contesten que siguen con ella. Necesitan poder hablarse por el puerto
  8000, y nuestra propia red cerrada no las dejaba. El laboratorio lo comprobó congelando la API de Kubernetes 40 segundos:
  [31 segundos sin aceptar un pago](https://github.com/christianescamilla15-cell/acuse/actions/runs/51336962590) por una
  falla que no era de la base. Con ese puerto abierto entre ellas, la misma falla ya no detiene nada.
- Las filas cerradas se quedan en `salidas`. No estorban para buscar trabajo (no están en el índice), pero ocupan disco:
  falta una purga con fecha, y no existe todavía.
- La carrera entre peticiones iguales, dos despachadores y acuses simultáneos sólo se ve con el motor de verdad:
  `tests/test_servicio_postgres.py` corre contra PostgreSQL en el CI y ahí no se puede omitir.
