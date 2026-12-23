# Siete fallas con carga encima

Corrida del 2026-12-23 ([bitácora](https://github.com/christianescamilla15-cell/acuse/actions/runs/51317806204)): 40 pagos por segundo durante 10 minutos.

**Cuadra**: 24,000 pagos aceptados y 24,000 abonados (banco-norte MXN $527,732,490.50, banco-norte USD $56,250,022.99, banco-sur MXN $547,570,203.67, banco-sur USD $59,313,198.48).

- Un emisor que se conforma con «me contestó que sí» habría perdido **310** (MXN $13,318,836.01, USD $1,765,960.21).
- Llegaron más de una vez y se abonaron una: **2,278**.
- El cliente hizo 29,959 peticiones: {'202': 24000, '503': 5239, '200': 480, '422': 240}.
- Tardaron en aceptarse, desde la hora en que tocaba pedirlos (ms): {'p50': 11.0, 'p95': 3310.9, 'p99': 20658.2}.
- Tardaron en confirmarse (s): {'p50': 0.54, 'p95': 46.49, 'p99': 94.19, 'maxima': 107.73}.
- Objetivos, con todo y fallas: aceptar 82.513% (meta 99.5 %); confirmar en 30 s 93.433% (meta 99 %). Son metas de un mes; siete fallas en 10 minutos las rompen, y para eso está la alarma de presupuesto.
- Terraform al final: sin diferencias; la llave no está en su estado.

| Segundo | Falla | Qué debía pasar | ¿Pasó? | Peticiones con error | Sin aceptar nada (s) | Medido |
|---:|---|---|---|---:|---:|---|
| 20 | Muere una réplica de la API | Las otras dos siguen aceptando | sí | 0 | 0.1 | pod: acuse-api-6d4547dd98-9v7gf; completa_en_s: 4.7 |
| 58 | Muere un despachador | El otro termina lo que dejó a medias | sí | 0 | 0.1 | pod: despachador-banco-norte-6868c65b69-8dbqp; completa_en_s: 4.7 |
| 93 | Muere el banco con pagos en memoria | Ya había dicho que sí; sin acuse, se le mandan otra vez | sí | 0 | 0.1 | pods: ['banco-5f95c86b8d-8fcv9', 'banco-5f95c86b8d-vb5qb']; completa_en_s: 5.8 |
| 130 | Muere la base primaria | Otra toma el mando con todo lo aceptado | sí | 4673 | 21.6 | era: acuse-bd-1; es: acuse-bd-2; relevo_en_s: 18.5; completa_en_s: 41.0 |
| 262 | Alguien borra a mano una regla de red | Los envíos se ven bien y aun así suena; Terraform dice qué falta y lo repone; el otro banco ni se entera | sí | 0 | 0.1 | alarma_en_s: 91.1; envios_que_se_vieron_bien: 5029; envios_que_se_vieron_mal: 0; terraform_dijo: kubernetes_network_policy_v1.acusar["banco-norte"] will be created; al_corriente_en_s: 11.2; peor_espera_del_vecino_s: 0.8 |
| 408 | Se despliega una versión que no arranca | No llega a atender a nadie y Helm regresa a la anterior | sí | 0 | 0.1 | terraform_salio_con: 1; helm_dijo: Rollback to 1; despachadores_sanos: {'banco-norte': 2, 'banco-sur': 2} |
| 536 | Se vacía el nodo de la base primaria | Entrega el mando antes de irse | sí | 559 | 5.7 | nodo: acuse-worker3; vacio_en_s: 12.5; era: acuse-bd-2; es: acuse-bd-3; completa_en_s: 11.5 |

El cuadre se prueba a sí mismo alterando una fila de cada manera. un abono que falta en el banco: se notó, un abono repetido con otra clave: se notó, un centavo de más en el banco: se notó, un abono que fue al otro banco: se notó, un aceptado que Acuse no tiene: se notó, una entrega que nadie pidió: se notó, una entrega que quedó sin confirmar: se notó, las tres cuentas vacías: se notó.
