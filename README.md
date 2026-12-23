# Courier · `acuse`

[![ci](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml)
[![plataforma](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml)
[![seguridad](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml)

**Español** · [English](README.en.md)

**Que el banco conteste que sí no significa que tenga el pago.**

Courier manda órdenes de pago a bancos y no da ninguna por entregada hasta que el banco confirma, con firma, qué fue lo
que guardó. Aquí están el servicio, la plataforma donde corre (Kubernetes, Terraform, Helm, PostgreSQL y Prometheus) y un
laboratorio que rompe todo eso de siete maneras mientras entran pagos.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/evidencia/corrida-es-oscuro.svg">
  <img src="docs/evidencia/corrida-es-claro.svg" alt="Alguien borra una regla de red: los envíos exitosos suben y no se confirma ni un pago. Con la regla borrada, los envíos contestados por banco-norte suben, porque lo que nadie confirma se manda otra vez. La edad del pago más viejo sin confirmar llega a 105 segundos. banco-sur no se atrasa.">
</picture>

La falla 5 es la que casi ningún sistema nota. Alguien borra a mano la regla de red por la que el banco avisa que guardó.
El banco sigue contestando «recibido», así que quien manda no ve un solo error. La alarma suena a los **91 s** porque
vigila otra cosa: cuánto lleva esperando el pago más viejo sin confirmar.

## Siete fallas en una corrida

| | Falla | Qué pasó | Sin aceptar pagos |
|---:|---|---|---:|
| 1 | Muere una réplica de la API | Las otras dos siguen aceptando. Vuelve en 4.7 s | 0.1 s |
| 2 | Muere un despachador | El otro termina lo que dejó a medias. Vuelve en 4.7 s | 0.1 s |
| 3 | Muere el banco con pagos en memoria | Ya había dicho que sí. Como no confirma, se le mandan otra vez | 0.1 s |
| 4 | Muere la base primaria | Otra instancia toma el mando en 18.5 s, con todo lo aceptado. Quince son a propósito: espera a que venza el turno de la anterior, para que nunca haya dos | 21.6 s |
| 5 | Alguien borra a mano una regla de red | La alarma suena a los 91 s. `terraform plan` señala la regla que falta, `apply` la repone y en 11.2 s no queda atraso. El otro banco ni se entera | 0.1 s |
| 6 | Se despliega una versión que no arranca | No llega a atender a nadie y Helm regresa solo a la anterior | 0.1 s |
| 7 | Se vacía el nodo de la base primaria | Entrega el mando antes de irse. Completa en otro nodo a los 11.5 s | 5.7 s |

**24,000 pagos aceptados y 24,000 abonados, iguales al centavo** en tres cuentas llevadas por separado: la del
cliente, la de Courier y la de cada banco. Un emisor que se conformara con el «recibido» habría perdido 310, por
$13,318,836.01 MXN y $1,765,960.21 USD. 2,278 llegaron más de una vez y se abonaron una sola.

La corrida se repite cuando cambia el servicio o la plataforma, y una vez por semana, en un clúster que nace y muere en
GitHub Actions. Lo que dejó ésta: [docs/evidencia](docs/evidencia/README.md).

## Cómo funciona

1. **Aceptar.** El pago y su pendiente se escriben en una sola transacción, en dos nodos de PostgreSQL, antes de contestar
   202. La clave del cliente hace que repetir la petición no cree otro pago.
2. **Mandar.** Hay un despachador por banco. Toma prestado un lote por 20 segundos; si se muere, el préstamo vence y otro
   lo toma. Mientras manda no deja nada bloqueado en la base.
3. **Confirmar.** El banco guarda y avisa con un acuse firmado que trae la huella de lo que guardó. Si en 10 segundos no
   llega, se manda lo mismo con la misma clave y el banco la reconoce.
4. **Vigilar.** Las alarmas miran la edad de lo pendiente, lo que el banco dice que guardó y el presupuesto de errores.
   Cada una se prueba haciéndola sonar.

[Diagramas y capas](docs/arquitectura/README.md#6-el-servicio) · [Once decisiones, con lo que costó cada
una](docs/adr/) · [Qué hacer cuando suena](RUNBOOK.md#el-servicio-en-kubernetes)

## Pruébalo

| | |
|---|---|
| En el navegador | [ch-demo-acuse.vercel.app](https://ch-demo-acuse.vercel.app): la idea en tres minutos, con receptores simulados ([guion](docs/modelo.md#la-demo)) |
| Esa demo en tu máquina | `docker build -t acuse . && docker run --rm -p 8000:8000 acuse` |
| El servicio completo | Dos `terraform apply` y un comando para romperlo: [plataforma/README.md](plataforma/README.md) |

## Lo que no es

- **Los bancos son simulados.** Contestan que sí y guardan después, que es justo el comportamiento que hay que aguantar,
  pero no hablan el formato de ningún banco real.
- **No ha corrido en una nube.** El laboratorio es un clúster de cuatro nodos en una sola máquina. Lo que faltaría para
  producción está en el [ADR 0010](docs/adr/0010-dos-pilas-y-lo-que-no-cubren.md).
- **No identifica al cliente.** El acuse del banco va firmado; quien pide el pago, todavía no se autentica.
- **Entrega al menos una vez.** Que no se abone doble depende de que el banco respete la clave. Uno que la ignore puede
  abonar dos veces, y Courier no tiene cómo impedirlo.

## Cómo está probado

[133 reglas, cada una con su prueba](docs/reglas.md); una prueba revisa que no falte ninguna.

| | |
|---|---|
| Muertes a media operación | 144 historias que matan al despachador y al banco en cada paso: ningún pago perdido ni duplicado. El mismo recorrido con un emisor que se conforma con el 202 pierde 17 |
| Carreras y candados | Contra PostgreSQL, en el CI |
| Contrato | Schemathesis genera peticiones desde el [OpenAPI del servicio](docs/api/servicio.json) y el de la demo |
| Alarmas | `promtool` hace sonar cada una con series armadas para eso |
| Infraestructura | `terraform test`, `tflint`, `kubeconform` y Trivy, sin levantar nada |
| Las cuentas | El cuadre altera una fila de cada manera posible y comprueba que se nota |

```bash
pip install -r requirements-dev.txt && pytest -q
```

Cada cambio pasa además CodeQL, Semgrep, Trivy, gitleaks sobre toda la historia y un inventario de componentes
([SECURITY.md](SECURITY.md)).

## Licencia

MIT. Ver [LICENSE](LICENSE).
