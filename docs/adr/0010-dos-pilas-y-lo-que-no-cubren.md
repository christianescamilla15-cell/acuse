# ADR 0010 · Dos pilas de Terraform, y lo que no cubren

- Estado: aceptada · Fecha: 2026-12-23
- Después: la mitad de infraestructura de la lista de abajo ya está escrita, en el [ADR 0013](0013-la-nube-en-terraform.md)

## Contexto
El servicio se tiene que poder levantar desde cero con lo que hay en este repositorio, romper y volver a levantar. En una
máquina o en el CI, sin cuenta de nadie y sin costo.

## Decisión
- **Dos pilas.** `cluster` se crea una vez; `servicios` cambia con cada versión. Además un proveedor no se puede
  configurar con algo que el mismo `apply` todavía no ha creado: juntas, funcionan el primer día y fallan el segundo.
- **Un clúster de kind**, con un nodo de control y tres de trabajo: uno por instancia de la base, y se puede vaciar uno
  sin quedarse sin réplica.
- **Todo empieza cerrado.** Cada espacio nace sin entrada ni salida y con el nivel de seguridad `restricted`; cada camino
  permitido es un recurso con nombre, y ninguna salida va «a cualquier parte». Un banco está en su propio espacio y sólo
  lo alcanza su despachador.
- **Las llaves no se guardan.** Entran por una variable efímera y se escriben con atributos de sólo escritura: no quedan en
  el estado ni en el plan. El laboratorio las busca ahí para comprobarlo.
- **Lo que hay es lo que está escrito**, y son dos preguntas. `terraform plan -detailed-exitcode` contesta por lo que
  Terraform maneja directo: espacios, cuotas y red. De un chart sólo sabe qué versión instaló, no si alguien cambió algo
  adentro. Eso lo contesta comparar lo que pidió Helm contra lo que corre (`kubectl diff`). Cada corrida termina con las
  dos, y cambia algo a mano para comprobar que la segunda sí lo nota.

## Qué se descartó
- **Argo CD o Flux.** Con un clúster y un repositorio, agregan otro sistema que cuidar. Con varios clústeres o equipos
  serían lo primero que pondría, y Terraform se quedaría sólo con la pila 1.
- **Un módulo por cada cosa.** Hay un solo consumidor. Dos bancos salen de un `for_each`, no de un módulo.

## Lo que esto NO demuestra
**Nunca se ha aplicado en una cuenta de nube.** Lo que corre es kind. Para llevarlo a una (EKS, por ejemplo) falta:

| Falta | Hoy |
|---|---|
| Red, clúster administrado y permisos de cada pieza | La pila 1 es kind: habría que escribir otra |
| Entrada con nombre y TLS | Un puerto del nodo, sin cifrar. Quien pide ya se identifica ([ADR 0014](0014-quien-pide-un-pago.md)) |
| Estado remoto con candado | Estado local: sirve para una persona |
| Las llaves en una bóveda, con rotación | Se pasan por variable |
| Respaldos de la base y su restauración ensayada | No hay. Tres réplicas no son un respaldo: copian también los errores |
| A quién avisar y en qué turno | Las alarmas suenan y nadie contesta |
| Crecer solo con la carga | Réplicas fijas |

## Consecuencias
- Se puede romper sin miedo, y por eso se rompe en cada cambio.
- Los tiempos medidos (un relevo de la base, una versión que se regresa) son de cuatro contenedores en una máquina
  prestada. Sirven para comparar una versión con otra, no para prometérselos a nadie.
