# ADR 0013 · Lo que Acuse necesita de AWS, y lo que un emulador no puede demostrar

- Estado: aceptada · Fecha: 2026-12-25

## Contexto
El [ADR 0010](0010-dos-pilas-y-lo-que-no-cubren.md) dejó una lista de lo que falta para salir del laboratorio. La mitad es
infraestructura y se puede escribir y probar sin pagar una cuenta. Esa mitad es ésta.

## Decisión
**Dos pilas más.** `aws/estado` guarda el estado de Terraform, cifrado, con versiones y candado. `aws/nube` es todo lo
demás, en la región de México.

| Faltaba | Ahora |
|---|---|
| Red, clúster administrado y permisos de cada pieza | Tres zonas, un clúster que no se ve desde internet y una identidad por proceso |
| Estado remoto con candado | Un segundo `apply` no entra mientras otro corre |
| Las llaves en una bóveda, con rotación | Secrets Manager. Las de los bancos se cambian subiendo un número; la maestra de la base la rota AWS |
| Respaldos y su restauración ensayada | Regresar a cualquier segundo de 35 días, copias que nadie borra antes de 30, y cada lunes AWS restaura la última en otra base y avisa cómo salió |
| A quién avisar | Un correo, también cuando el gasto del mes se sale de lo previsto. El turno sigue sin existir |

**Los nodos no tienen salida a internet, sólo a los bancos.** La red no tiene la ruta `0.0.0.0/0`: hay una por cada
dirección que dio cada banco, y una más ancha que /24 no se acepta. Quien se meta a un pod no tiene por dónde sacar los
datos, aunque borre las reglas de Kubernetes. Lo que el clúster necesita de AWS llega por dentro.

**El despachador no puede leer las llaves de los bancos.** Manda pagos y no puede firmar el acuse que los da por
entregados. Sólo quien verifica las lee.

**GitHub publica imágenes sin guardar ninguna llave de AWS**, sólo desde `main` y sólo a un repositorio, donde una
etiqueta no se puede volver a escribir.

## Cuánto cuesta
Encendido todo el mes, con los precios públicos de AWS para México al 25 de diciembre de 2026, en dólares y sin
impuestos:

| Pieza | Al mes |
|---|---:|
| Base `db.m7g.large` en dos zonas, con 100 GB | 281.16 |
| Tres nodos `m7i.large`, con su disco | 244.39 |
| Nueve servicios de AWS por dentro, en tres zonas | 206.95 |
| Tres salidas a los bancos, con dirección fija | 114.43 |
| El clúster | 73.00 |
| Llaves y secretos | 4.60 |
| **Total** | **924.53** |

Aparte va lo que depende del uso: tráfico, bitácoras y copias. La pila avisa al 80 % de 1,100.

**No tener salida general cuesta unos 207 dólares al mes**, casi lo mismo que los nodos. Con una ruta a cualquier parte
esas nueve puertas sobrarían. Se paga porque es lo único que sigue en pie si alguien ya está adentro.

## Cómo se probó
- **Lo que promete**: 14 pruebas de Terraform, sin cuenta, en unos segundos.
- **Que las pruebas sirven**: `sabotajes.py` quita 14 defensas, una por una, y las 14 veces alguna prueba lo nota.
- **Que se puede aplicar**: `ensayo.py` levanta un AWS emulado y hace el recorrido entero. Crea lo que éste conoce, comprueba que
  aplicar otra vez no cambia nada, busca los secretos en todas las versiones del estado, intenta un segundo `apply`, corta
  a mano el camino a un banco para ver que se note y se reponga, y destruye hasta que no queda nada.

## Lo que esto NO demuestra
**Sigue sin aplicarse en una cuenta real.** El emulador contesta como AWS, pero no enciende máquinas ni hace valer
permisos. Y no conoce once piezas (`SIN_EMULADOR` en `ensayo.py`): los complementos del clúster, quién lo administra, la
liga entre cada proceso y su identidad, la restauración semanal y el aviso de gasto. De ésas sólo se revisa lo que se
pediría, con las pruebas de Terraform. De otras cinco acepta un dato y luego no lo devuelve (`LO_OLVIDA`), así que un
cambio en ese dato pasaría sin que el ensayo lo note.

| Sigue faltando | Por qué |
|---|---|
| Instalar el servicio ahí | La pila `servicios` todavía crea su base dentro del clúster y recibe las llaves por variable |
| Entrada con nombre y TLS | Depende del dominio de cada quien. Quien pide ya se identifica ([ADR 0014](0014-quien-pide-un-pago.md)) |
| Quién despliega | El clúster no se ve desde internet, así que GitHub no puede. Aquí sí pondría Argo CD o Flux, desde adentro |
| Crecer solo con la carga | Los nodos tienen mínimo y máximo, pero nadie los mueve |
| Lo de toda la cuenta: CloudTrail, GuardDuty, permisos máximos | Es de la organización, no de un servicio |

## Qué se descartó
- **Módulos públicos** (`terraform-aws-modules`). Ahorran la mitad de las líneas, y traen cientos de opciones que nadie
  revisó. Con un solo clúster, prefiero que cada recurso se pueda leer.
- **Aurora.** Relevo más rápido y réplicas de lectura que este servicio no necesita. Si la base de un solo escritor se
  queda corta, es lo siguiente que mediría.
- **Una sola zona para las puertas de AWS.** Ahorra unos 138 dólares al mes, y perder esa zona dejaría a las otras dos sin
  poder bajar una imagen ni leer un secreto.
