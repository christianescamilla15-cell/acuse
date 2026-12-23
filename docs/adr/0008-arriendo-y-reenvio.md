# ADR 0008 · Tomar prestado, mandar, y volver a mandar hasta que confirmen

- Estado: aceptada · Fecha: 2026-12-23

## Contexto
Mandar un pago por la red tiene dos finales que desde afuera se ven iguales: no llegó, o llegó y se perdió la respuesta.
Y uno peor, que se ve bien: el receptor contestó que sí y se murió antes de guardarlo.

Ningún protocolo entrega «exactamente una vez» por la red. Lo que sí se puede es que el **efecto** ocurra una vez: mandar
al menos una, y que el receptor reconozca la repetida.

## Decisión
- **Arriendo, no candado.** Un despachador toma un lote por N segundos y cierra la transacción antes de mandar. Un banco
  lento no deja filas bloqueadas, y si el proceso muere, su lote queda libre solo al vencer.
- **El resultado lo asienta quien todavía tiene el arriendo.** Un proceso que se congeló y despierta tarde trae un
  arriendo viejo: lo que quiera escribir se descarta. Sin eso pisaría lo que ya hizo su relevo.
- **El arriendo alcanza para el peor caso o el proceso no arranca.** `⌈lote ÷ hilos⌉ × 3 × espera < arriendo` se
  comprueba al iniciar. Son tres porque la espera vale para cada paso de un envío: conectar, escribir y oír la respuesta.
  Es la clase de error que no falla en pruebas y duplica envíos con la primera lentitud.
- **Un «sí» del receptor abre un plazo, no cierra nada.** Si vence sin acuse, se manda lo mismo: mismos bytes, misma clave.
  Cada reenvío espera el doble, hasta ocho veces el plazo: a quien está atrasado no se le ayuda insistiendo.
- **El acuse trae la huella de lo que GUARDÓ.** Si guardó otra cosa, no es esta entrega.
- **Lo que el receptor nunca va a aceptar se aparta** y espera a una persona. Son los códigos que hablan del pago: 400,
  413, 415 y 422. Los que hablan de la puerta (una redirección, 401, 403, 404) se reintentan: suelen ser de alguien que
  movió algo del otro lado, y apartar por eso todo lo de un banco dejaría cientos de pagos por reabrir a mano. El 409
  también: es lo que contesta quien todavía está procesando la primera copia.

## Lo que le pide al receptor
Dos cosas: reconocer una clave repetida, y confirmar lo que ya guardó. Son condiciones, no recomendaciones: **a quien no
reconozca la clave no se le puede conectar así**, porque un reenvío sería un segundo abono.

## Cómo se comprobó
`tests/test_servicio_muertes.py` mata al despachador y al banco en cada punto en que pueden morir, dos veces seguidas:
144 historias, ninguna pierde ni duplica un pago. La misma prueba corre un emisor que se conforma con el 202: en esas
mismas historias pierde 17. Con procesos, red y base de verdad, lo repite `laboratorio/caos.py`: congela al banco para
encontrar a un despachador con envíos a medias, lo mata ahí y espera a que otro los termine.

## Consecuencias
- Hay envíos repetidos en la red, y pueden llegar en otro orden. Está bien para pagos independientes; no lo estaría para
  algo que dependa del anterior.
- Entre que un pago se perdió del otro lado y se vuelve a mandar pasa el plazo completo. Es el precio de no poder
  distinguir «tarda» de «se perdió».
