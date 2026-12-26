# Courier · `acuse`

[![ci](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/ci.yml)
[![plataforma](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/plataforma.yml)
[![seguridad](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/acuse/actions/workflows/seguridad.yml)

**Español** · [English](README.en.md)

**Que el banco conteste que sí no significa que tenga el pago.**

Courier manda órdenes de pago a bancos y no da ninguna por entregada hasta que el banco confirma, con firma, qué fue lo
que guardó. Aquí están el servicio, la plataforma donde corre (Kubernetes, Terraform, Helm, PostgreSQL y Prometheus) y un
laboratorio que rompe todo eso de ocho maneras mientras entran pagos.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/evidencia/corrida-es-oscuro.svg">
  <img src="docs/evidencia/corrida-es-claro.svg" alt="Alguien borra una regla de red: los envíos exitosos suben y no se confirma ni un pago. Con la regla borrada, los envíos contestados por banco-norte suben, porque lo que nadie confirma se manda otra vez. La edad del pago más viejo sin confirmar llega a 105 segundos. banco-sur no se atrasa.">
</picture>

La falla 5 es la que casi ningún sistema nota. Alguien borra a mano la regla de red por la que el banco avisa que guardó.
El banco sigue contestando «recibido», así que quien manda no ve un solo error. La alarma suena a los **94 s** porque
vigila otra cosa: cuánto lleva esperando el pago más viejo sin confirmar.

## Ocho fallas en una corrida

| | Falla | Qué pasó | Sin aceptar pagos |
|---:|---|---|---:|
| 1 | Muere una réplica de la API | Las otras dos siguen aceptando. Vuelve en 4.6 s | 0.1 s |
| 2 | Muere un despachador con envíos a medias | Al vencerse su turno, otro los termina: 6 pagos, confirmados en 20.3 s | 0.5 s |
| 3 | Muere el banco con pagos en memoria | Ya había dicho que sí. Como no confirma, se le mandan otra vez | 0.0 s |
| 4 | Muere la base primaria | Otra instancia toma el mando en 18.4 s, con todo lo aceptado. De ésos, 15 son a propósito: espera a que venza el turno de la anterior, para que nunca haya dos | 21.1 s |
| 5 | Alguien borra a mano una regla de red | La alarma suena a los 94 s. `terraform plan` señala la regla que falta, `apply` la repone y en 10.2 s no queda atraso. El otro banco ni se entera | 0.5 s |
| 6 | Se despliega una versión que no arranca | No llega a atender a nadie y Helm regresa solo a la anterior, que puede con la base que dejó la nueva | 0.7 s |
| 7 | Se vacía el nodo de la base primaria | Entrega el mando antes de irse. Al devolver el nodo, vuelve a tener tres instancias en 11.2 s | 6.4 s |
| 8 | Kubernetes deja de contestar 40 s | Los pagos no pasan por él: nada se detiene, tampoco la base | 0.4 s |

Unas décimas son lo normal entre un pago y el siguiente: ahí no hubo pausa.

**36,000 pagos aceptados y 36,000 abonados, iguales al centavo** en tres cuentas llevadas por separado: la del
cliente, la de Courier y la de cada banco. Un emisor que se conformara con el «recibido» habría perdido 28, por
$1,067,614.74 MXN y $137,477.79 USD. 2,140 llegaron más de una vez y se abonaron una sola.

La corrida se repite cuando cambia el servicio o la plataforma, y una vez por semana, en un clúster que nace y muere en
GitHub Actions. Lo que dejó ésta: [docs/evidencia](docs/evidencia/README.md).

## Tres defectos, antes y después

El último lo encontró el laboratorio. Los otros dos salieron al revisar el código, y el laboratorio aprendió a provocarlos
antes de que se corrigieran:

| | [Antes](https://github.com/christianescamilla15-cell/acuse/actions/runs/51336962590) | [Después](https://github.com/christianescamilla15-cell/acuse/actions/runs/51354520078) |
|---|---:|---:|
| Si Kubernetes dejaba de contestar, la base sana se apagaba sola: nuestra propia red no dejaba que sus copias se hablaran ([ADR 0007](docs/adr/0007-postgresql-y-bandeja-de-salida.md)) | 31 s sin aceptar pagos | 0.4 s |
| Al regresar a la versión anterior, un pod nuevo no podía arrancar con la base que dejó la otra | No arrancaba | Arranca en 3.4 s |
| Con la base caída, las peticiones se quedaban colgadas ([ADR 0011](docs/adr/0011-contestar-que-no-de-inmediato.md)) | [799 sin respuesta](https://github.com/christianescamilla15-cell/acuse/actions/runs/51308229430) | 0 |

## Cómo funciona

1. **Aceptar.** Cada cliente firma lo que pide con su propia llave. El pago y su pendiente se escriben en una sola
   transacción, en dos nodos de PostgreSQL, antes de contestar 202. La clave de cada pago hace que repetirlo no cree otro.
2. **Mandar.** Cada banco tiene dos despachadores propios. Toman prestado un lote por 20 segundos; si uno se muere, el
   préstamo vence y otro lo toma. Mientras mandan no dejan nada bloqueado en la base.
3. **Confirmar.** El banco guarda y avisa con un acuse firmado con su propia llave, que trae la huella de lo que guardó. Si
   en 10 segundos no llega, se manda lo mismo con la misma clave y el banco la reconoce.
4. **Vigilar.** Las alarmas miran la edad de lo pendiente, lo que el banco dice que guardó y el presupuesto de errores.
   Cada una se prueba haciéndola sonar.

[Diagramas y capas](docs/arquitectura/README.md#6-el-servicio) · [Catorce decisiones, con lo que costó cada
una](docs/adr/) · [Qué hacer cuando suena](RUNBOOK.md#el-servicio-en-kubernetes)

## Pruébalo

<a href="https://ch-demo-acuse.vercel.app/?lang=es"><img src="docs/capturas/demo.png" alt="La demo. Se marcó que el banco se cae antes de guardar. El otro sistema dice «Entregado» y el banco abonó $0.00: perdido. Courier no recibió la confirmación, lo mandó otra vez y el banco abonó $1,520.75: llegó."></a>

La demo enseña 144 historias grabadas del servicio: cada una tumba a quien manda, al banco o a los dos, en dos vueltas
seguidas. Un sistema que se conforma con «recibido» pierde 17 de esos pagos. Courier, ninguno.

| | |
|---|---|
| En el navegador | [ch-demo-acuse.vercel.app](https://ch-demo-acuse.vercel.app/?lang=es): eliges qué se cae y cuándo, y ves quién pierde el pago |
| El modelo, en tu máquina | `docker build -t acuse . && docker run --rm -p 8000:8000 acuse`: un tablero que recorre la idea en tres minutos ([guion](docs/modelo.md#el-tablero)) |
| El servicio completo | Dos `terraform apply` y un comando para romperlo: [plataforma/README.md](plataforma/README.md) |
| Lo que necesitaría de AWS | Terraform, con un ensayo que lo crea y lo destruye sin cuenta ni costo: [plataforma/aws](plataforma/aws/README.md) |

## Lo que no es

- **Los bancos son simulados.** Contestan que sí y guardan después, que es justo el comportamiento que hay que aguantar,
  pero no hablan el formato de ningún banco real. Conectar uno pide un contrato con él, sus credenciales y su ambiente de
  pruebas.
- **No ha corrido en una nube.** El laboratorio es un clúster de cuatro nodos en una sola máquina. La infraestructura de
  AWS está escrita en Terraform y se aplica contra un emulador, menos once piezas que éste no conoce. Cuánto costaría y
  qué falta para producción está en el [ADR 0013](docs/adr/0013-la-nube-en-terraform.md).
- **Sabe qué sistema pide, no qué persona.** Quien reabre o cierra un pago apartado escribe su nombre, y nadie lo
  comprueba. Tampoco limita cuánto pide cada cliente ni cifra la entrada: eso va delante de él
  ([ADR 0014](docs/adr/0014-quien-pide-un-pago.md)).
- **Entrega al menos una vez.** Que no se abone doble depende de que el banco respete la clave. Uno que la ignore puede
  abonar dos veces, y Courier no tiene cómo impedirlo.

## Cómo está probado

[160 reglas, cada una con su prueba](docs/reglas.md); una prueba revisa que no falte ninguna.

| | |
|---|---|
| Muertes a media operación | 144 historias que matan al despachador y al banco en cada paso: ningún pago perdido ni duplicado. El mismo recorrido con un emisor que se conforma con el 202 pierde 17 |
| Carreras y candados | Contra PostgreSQL, en el CI |
| Contrato | Schemathesis genera peticiones desde el [OpenAPI del servicio](docs/api/servicio.json) y el del tablero |
| Alarmas | `promtool` hace sonar cada una con series armadas para eso |
| Infraestructura | `terraform test`, `tflint`, `kubeconform` y Trivy, sin levantar nada |
| Las cuentas | Se descompone una copia de las cuentas de trece maneras, y el cuadre las nota todas |

```bash
pip install -r requirements-dev.txt && pytest -q
```

Cada cambio pasa además CodeQL, Semgrep, Trivy, gitleaks sobre toda la historia y un inventario de componentes
([SECURITY.md](SECURITY.md)).

## Licencia

MIT. Ver [LICENSE](LICENSE).
