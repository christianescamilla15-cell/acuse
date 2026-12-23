# ADR 0011 · Con la base caída, contestar que no de inmediato

- Estado: aceptada · Fecha: 2026-12-23 · Completa la [0007](0007-postgresql-y-bandeja-de-salida.md)

## Contexto
La [primera corrida completa del laboratorio](https://github.com/christianescamilla15-cell/acuse/actions/runs/51308229430)
cuadró al centavo y aun así enseñó algo malo. En los 22 segundos que pasaron sin aceptar un pago mientras la base cambiaba
de primaria:

- 799 peticiones se quedaron colgadas hasta que el cliente se cansó (4 s), en vez de recibir un 503.
- La edad de lo pendiente desapareció del tablero 20 segundos, justo en el rato que había que ver.

Cada petición esperaba hasta 3 s una conexión libre y otros 3 s a que la base contestara. A 40 por segundo, los hilos se
acabaron enseguida y ya nadie atendía ni lo que no necesita base. `/metrics` hacía la misma fila, y Prometheus sólo espera
4 s.

## Decisión
**Un cortacircuitos en la API** ([`corte.py`](../../acuse/servicio/corte.py)). Cuando la base no contesta, durante medio
segundo se responde 503 sin preguntarle nada, y `/metrics` dice en el momento que no se sabe qué falta. Después pasa una
sola petición a probar; si le contestan, pasan todas.

- **Sólo lo abre la falta de base**: no hay conexión, el servidor se está apagando o dejó de ser la primaria. Un candado
  ocupado o una consulta lenta son problema de esa petición.
- **Un desenlace viejo no cuenta.** La petición que se quedó colgada de la primaria muerta falla cuando ya contesta la
  nueva; si eso abriera el circuito, la recuperación tendría recaídas.
- **Esperas más cortas**: 1 s por una conexión libre, 2 s para conectarse y 3 s para dar por muerta una conexión callada.
  Es raro que a una misma petición le toquen las tres. Si le tocan, el cliente se cansa antes y repite con su clave.
- **El 503 trae `Retry-After: 1`** y el cliente del laboratorio lo respeta, como haría uno de verdad.

## Qué se descartó
- **Más hilos y más conexiones.** Alarga el rato hasta que se acaban; no cambia lo que pasa después.
- **Reintentar dentro de la API.** El cliente ya tiene su clave y repetir es seguro. Hacerlo en los dos lados multiplica
  la carga cuando la base intenta levantarse.
- **Sacar de servicio al pod sin base.** Las tres réplicas comparten la base: saldrían las tres y el cliente vería una
  conexión rechazada, sin nada que le diga qué hacer.

## Resultado
| Mientras no había base primaria | [Antes](https://github.com/christianescamilla15-cell/acuse/actions/runs/51308229430) | [Después](https://github.com/christianescamilla15-cell/acuse/actions/runs/51317806204) |
|---|---:|---:|
| Peticiones que se quedaron sin respuesta | 799 | 0 |
| Segundos sin aceptar un pago | 22.3 | 21.6 |

El segundo renglón casi no cambió, y no tenía por qué: lo pone el relevo de la base, y 15 de esos segundos son el turno de
la primaria anterior ([ADR 0007](0007-postgresql-y-bandeja-de-salida.md)). Lo que cambió es que mientras tanto el cliente
recibe una respuesta con la que puede hacer algo. La edad de lo pendiente sigue sin poderse saber, pero ahora está dicho:
las lecturas de ese rato traen `acuse_libro_legible` en cero ([series](../evidencia/series.json)), y si dura, suena su
alarma.

## Consecuencias
- Hay más respuestas de error que antes, y es lo correcto: no hacen esperar a nadie y dicen qué hacer. El objetivo de
  aceptar se cuenta por petición, así que en ese rato se ve peor.
- Los primeros uno o dos segundos siguen siendo lentos: alguien tiene que notar que la base no está.
- **También los primeros después de que vuelve**: todos repiten a la vez. Hubo corridas sin una sola petición colgada y otra
  con [11 de 42,292](https://github.com/christianescamilla15-cell/acuse/actions/runs/51349614317) que tardaron más de los 4 s
  que espera el cliente; su pago sí quedó, y la repetición lo encontró. Lo que sigue es un tope de peticiones en curso por
  réplica, y no existe todavía.
- Cada réplica lo averigua por su cuenta. No se avisan entre ellas.
