# El modelo de entrega

La idea de la que sale todo lo demás, y el tablero que la recorre en tres minutos. Para el servicio que la usa de verdad
empieza por el [README](../README.md).

## El problema: el éxito silencioso

Un sistema que falla con ruido se arregla el mismo día. Uno que **reporta éxito sin haber logrado nada** puede seguir
así por semanas. Estos tres casos son el mismo: el proceso mide lo que él hizo y no lo que ocurrió. Los números son
ilustrativos; las formas se repiten en la vida real.

### a) Enviado no es recibido

El emisor deja el archivo en un almacenamiento compartido, marca `entregado = true` y cierra la corrida. Del otro lado,
el proceso que debía leerlo nunca se construyó: quedó para una fase posterior y nadie volvió a mirarlo.

```
Tablero del emisor        1,180 liquidaciones · 1,180 entregadas · 100 %
Realidad del receptor     48 objetos apilados en el almacenamiento · 0 leídos
Antigüedad del más viejo  62 días
Cómo se descubrió         un reclamo del área de negocio
```

No hubo reintentos ni alarmas, y ninguna métrica se puso en rojo: el emisor midió su propia escritura y la llamó entrega.

### b) Ruteo por omisión

El canal de salida depende de un campo **opcional**. Si viene, la liquidación viaja por donde debe. Si no viene, el
código cae en un `else` que apunta al canal más común, porque «casi siempre es ése».

```
Liquidaciones del periodo          1,040
Con el campo opcional poblado        728  → canal correcto
Con el campo ausente o vacío         312  → canal por omisión (equivocado)
Errores registrados                    0
Alertas emitidas                       0
```

Las 312 se procesaron en el lugar equivocado, con acuse del receptor equivocado, y el destinatario legítimo no supo que
existían.

### c) Verde no significa que hizo algo

Un proceso programado corre todas las madrugadas, no encuentra insumo y termina con código `0`. El tablero lo pinta
verde, y lleva semanas sin hacer nada.

```
Corridas consecutivas exitosas          41
Duración media                        2.3 s   (una corrida real toma ~4 min)
Registros procesados en esas 41          0
Tiempo sin procesar                 6 semanas
```

Mientras «terminó bien» y «procesó algo» sean la misma métrica, la diferencia no se ve.

## Qué decide el modelo

| Problema | Decisión |
|---|---|
| El emisor se declara a sí mismo entregado | `ENVIADO` y `ACUSADO` son estados distintos, y `Entrega.entregado` sólo es verdadero en `ACUSADO` |
| El acuse no tiene autor | Exige `acuse_por`: quién confirmó. Sin autor no hay acuse |
| Se envió hace semanas y nadie confirma | Cada canal tiene su `plazo_acuse_s`. Al vencer, la entrega pasa a `SIN_ACUSE`, que es un estado de problema |
| El canal se elige por un campo ausente | Se rutea por reglas declaradas. Si ninguna aplica, la entrega queda `RECHAZADO` con su motivo; no hay canal por omisión |
| Dos reglas se pisan | El `Enrutador` valida la ambigüedad al construirse: misma condición y misma prioridad es un `ValueError` |
| Una corrida sin insumo parece exitosa | La corrida reporta qué hizo. Cero trabajos es un resultado distinto, `SIN_INSUMO` |
| La distancia entre enviado y confirmado no se mide | `Brecha` por canal: enviados, confirmados, vencidos y la antigüedad del más viejo |
| Un reintento duplica la liquidación | Clave de `idempotencia`: misma clave, misma entrega |

## Los estados

```
                          ┌──────────────┐
                          │  PENDIENTE   │  aceptada, aún no se intenta
                          └──────┬───────┘
                                 │  despachar
                 ┌───────────────┼────────────────┐
        el canal │       el canal acepta          │ ninguna regla
         rechaza │               │                │ la cubre
                 ▼               ▼                ▼
          ┌─────────────┐  ┌───────────┐   ┌──────────────┐
          │   FALLIDO   │  │  ENVIADO  │   │  RECHAZADO   │
          └─────────────┘  └─────┬─────┘   └──────────────┘
                                 │
                 ┌───────────────┴────────────────┐
     el receptor │                                │  vence el plazo
        confirma ▼                                ▼  sin confirmación
          ┌─────────────┐                  ┌──────────────┐
          │   ACUSADO   │  ← entregada     │  SIN_ACUSE   │
          └─────────────┘                  └──────────────┘
```

La línea que sostiene el proyecto está entre `ENVIADO` y `ACUSADO`. El primero lo afirma quien manda («lo puse en el
canal») y el segundo sólo lo puede afirmar quien recibe («lo tengo»), con nombre y hora. El emisor no puede acusar sus
propios envíos: sería el mismo dato contado dos veces.

Falta una flecha en el dibujo, la menos obvia: de `FALLIDO` también se llega a `ACUSADO`. Que el emisor no oyera la
respuesta no quiere decir que no llegó, y el receptor sabe mejor que él lo que tiene
([ADR 0012](adr/0012-a-que-acuse-se-le-cree.md)).

```python
ESTADOS_ABIERTOS = {PENDIENTE, ENVIADO}                 # todavía deben algo
ESTADOS_PROBLEMA = {SIN_ACUSE, FALLIDO, RECHAZADO}      # necesitan a una persona
```

## Los dos números

| Número | Qué significa | Quién lo afirma | ¿Se infla solo? |
|---|---|---|---|
| Entregado según el emisor | `ENVIADO + ACUSADO`: salió por el canal | El emisor | Sí, con reintentos, duplicados y receptores caídos |
| Entregado y confirmado | `ACUSADO`: el receptor lo tiene | El receptor | No: alguien del otro lado tuvo que responder |

```
Canal          emisor dice   confirmado   brecha   más antiguo
──────────────────────────────────────────────────────────────
sincrono            412          412          0          —
asincrono           388          361         27      1 h 42 m
lote                240            0        240      3 d 06 h   ← aquí vive el caso (a)
```

## El tablero

Corre en tu máquina:

```bash
docker build -t acuse . && docker run --rm -p 8000:8000 acuse        # y abre http://127.0.0.1:8000
```

No es la demo publicada: [ésa](https://ch-demo-acuse.vercel.app/?lang=es) enseña historias grabadas del servicio. Aquí se
mueve el modelo con las manos. Los tres canales están simulados y cada uno enseña una cosa: el **síncrono** confirma en la misma llamada y sirve de
línea base; el **asíncrono** confirma después, así que la entrega vive un rato en `ENVIADO`; el de **lote** confirma por
grupo, y sin quien lo lea abre una sola brecha grande y visible.

El tablero arranca vacío a propósito: un sistema sin datos no debe verse igual que uno sano.

1. **Encola trabajos.** El detalle de cada uno dice qué regla lo ruteó y por qué.
2. **Encola uno que ninguna regla cubre.** Sale `RECHAZADO`, con la lista de reglas que se evaluaron. Es el caso (b).
3. **Despacha.** «Entregado según el emisor» sube y «confirmado» se queda en cero. Es el caso (a), en el instante en que
   un sistema roto diría 100 %.
4. **Confirma como receptor**, con nombre. Sólo entonces se mueve el segundo número. El emisor no tiene ese botón.
5. **Deja vencer el plazo** o fuerza el barrido: lo que nadie confirmó cae a `SIN_ACUSE`.
6. **Corre sin insumo.** La corrida dice que procesó cero y no se cuenta como éxito. Es el caso (c).
