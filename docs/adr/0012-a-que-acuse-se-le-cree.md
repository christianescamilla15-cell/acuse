# ADR 0012 · A qué acuse se le cree

- Estado: aceptada · Fecha: 2026-12-23 · Completa la [0002](0002-acuse-verificable.md) y modifica la
  [0004](0004-maquina-de-estados-por-eventos.md)

## Contexto
Todo descansa en que el acuse es la única prueba de una entrega. Una revisión del servicio encontró dos maneras de
equivocarse con él, una por cada lado:

- **Se rechazaba uno bueno.** Sólo se aceptaba sobre lo `ENVIADO`. Si el banco guardaba el pago pero contestaba tarde,
  para nosotros ese envío había fallado, y su acuse no contaba. Con un banco que *siempre* contesta tarde, el pago estaba
  abonado y aquí se seguía mandando, con la alarma sonando.
- **Se podía creer uno ajeno.** Todos los bancos firmaban con la misma llave, y nadie comparaba quién confirmaba con a
  quién se le mandó. Un banco podía cerrar el pago de otro, y ese pago ya no se volvía a mandar.

## Decisión
- **Vale aunque creyéramos que falló.** Que no se oyera la respuesta no quiere decir que no llegó, y el acuse trae la
  huella de lo guardado: es mejor prueba que nuestro error. Cierra también lo que estaba apartado.
- **No vale sobre lo que no consta que salió** (`PENDIENTE`): se contesta `aun_no_enviada` y el banco lo repite. Suele ser
  una carrera de milésimas entre su acuse y nuestro asiento.
- **Sólo confirma aquél a quien se le mandó.** Al que quiera confirmar lo de otro se le contesta `desconocida`, y el
  intento queda en la historia de la entrega.
- **Una llave por banco.** La API las tiene todas y escoge por el nombre que viene dentro de lo firmado; cada banco tiene
  sólo la suya. Dos iguales, una corta o una que falte, y el servicio no arranca.
- **Una persona puede cerrar lo apartado**, con su nombre y el motivo. No lo vuelve entregado. Si después llega el acuse,
  se registra y la historia lo advierte: puede que se haya pagado por dos lados.

## Qué se descartó
- **Firmas con llave pública**, para que ni Courier pudiera fabricar un acuse. Es mejor, y es lo que pediría un banco de
  verdad. Aquí la llave compartida alcanza para lo que se quiere demostrar y se puede revisar de un vistazo.
- **Alargar la espera al mandar**, para que casi nunca haya que creerle a un acuse sin respuesta. Cambia el tamaño del
  problema, no el problema, y tiene hilos ocupados justo cuando el banco está lento.

## Consecuencias
- La tabla de estados pasa a 19 transiciones válidas y 17 inválidas: se agrega `FALLIDO` + acuse → `ACUSADO`.
- Agregar un banco es agregar también su llave.
- Rotar una llave tiene un rato en que los dos lados no coinciden. Esos acuses se contestan con 401 y el banco los repite.
