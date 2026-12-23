# 8 fallas con carga encima

Corrida del 2026-12-23 ([bitácora](https://github.com/christianescamilla15-cell/acuse/actions/runs/51354520078)): 40 pagos por segundo durante 15 minutos.

**Cuadra**: 36,000 pagos aceptados y 36,000 abonados (banco-norte MXN $798,856,438.68, banco-norte USD $85,580,735.21, banco-sur MXN $812,361,453.01, banco-sur USD $90,867,089.11).

- Un emisor que se conforma con «me contestó que sí» habría perdido **28** (MXN $1,067,614.74, USD $137,477.79).
- Llegaron más de una vez y se abonaron una: **2,140**.
- El cliente hizo 42,723 peticiones: {'202': 36000, '503': 5643, '200': 720, '422': 360}.
- Tardaron en aceptarse, desde la hora en que tocaba pedirlos (ms): {'p50': 8.7, 'p95': 236.4, 'p99': 15916.8}.
- Tardaron en confirmarse (s): {'p50': 0.51, 'p95': 18.57, 'p99': 88.2, 'maxima': 106.09}.
- Objetivos, con todo y fallas: aceptar 86.792% (meta 99.5 %); confirmar en 30 s 95.858% (meta 99 %). Son metas de un mes; 8 fallas en 15 minutos las rompen, y para eso está la alarma de presupuesto.
- Terraform al final: sin diferencias; ninguna llave en su estado. Cada banco tiene sólo su llave.
- El chart al final: sin diferencias. Un cambio a mano adentro se nota con `kubectl diff` y no con `terraform plan`.

| Segundo | Falla | Qué debía pasar | ¿Pasó? | Peticiones con error | Sin aceptar nada (s) | Medido |
|---:|---|---|---|---:|---:|---|
| 20 | Muere una réplica de la API | Las otras dos siguen aceptando | sí | 0 | 0.1 | pod: acuse-api-7694755b7d-4rlhd; completa_en_s: 4.6 |
| 57 | Muere un despachador con envíos a medias | Al vencerse su turno, otro los termina | sí | 0 | 0.5 | pod: despachador-banco-norte-768787d858-895bg; dejo_a_medias: 6; confirmadas_en_s: 20.3 |
| 110 | Muere el banco con pagos en memoria | Ya había dicho que sí; sin acuse, se le mandan otra vez | sí | 0 | 0.0 | pods: ['banco-85dc7dbd85-cg74q', 'banco-85dc7dbd85-jkdrw']; completa_en_s: 3.4 |
| 144 | Muere la base primaria | Otra toma el mando con todo lo aceptado | sí | 4834 | 21.1 | era: acuse-bd-1; es: acuse-bd-2; relevo_en_s: 18.4; completa_en_s: 31.6 |
| 267 | Alguien borra a mano una regla de red | Los envíos se ven bien y aun así suena; Terraform dice qué falta y lo repone; el otro banco ni se entera | sí | 0 | 0.5 | alarma_en_s: 93.8; envios_que_se_vieron_bien: 5274; envios_que_se_vieron_mal: 0; terraform_dijo: kubernetes_network_policy_v1.acusar["banco-norte"] will be created; al_corriente_en_s: 10.2; peor_espera_del_vecino_s: 1.1 |
| 410 | Se despliega una versión que no arranca | No llega a atender a nadie y Helm regresa a la anterior, que puede con la base que dejó la nueva | sí | 0 | 0.7 | terraform_salio_con: 1; helm_dijo: Rollback to 1; despachadores_sanos: {'banco-norte': 2, 'banco-sur': 2}; pod_nuevo_con_la_base_nueva_en_s: 3.4 |
| 539 | Se vacía el nodo de la base primaria | Entrega el mando antes de irse | sí | 786 | 6.4 | nodo: acuse-worker; vacio_en_s: 8.3; era: acuse-bd-2; es: acuse-bd-3; completa_tras_devolverlo_en_s: 11.2 |
| 589 | Kubernetes deja de contestar | Los pagos no pasan por él: nada se detiene, tampoco la base | sí | 0 | 0.4 | sin_contestar_s: 40.1; volvio_en_s: 0.2; la_primaria_sigue_siendo: acuse-bd-3 |

El cuadre se prueba a sí mismo con 13 copias descompuestas de las cuentas. un abono que falta en el banco: se notó, un abono repetido con otra clave: se notó, un abono que nadie mandó: se notó, un centavo de más en el banco: se notó, un centavo de más en lo que pidió el cliente: se notó, un abono que fue al otro banco: se notó, un pago que Acuse mandó al banco que no era: se notó, la misma clave con otro contenido: se notó, un aceptado que Acuse no tiene: se notó, un id que no es el que se le dio al cliente: se notó, una entrega que nadie pidió: se notó, una entrega que quedó sin confirmar: se notó, las tres cuentas vacías: se notó.
