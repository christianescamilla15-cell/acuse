# ADR 0009 · Qué se promete y cuándo suena

- Estado: aceptada · Fecha: 2026-12-23

## Contexto
Las alarmas de costumbre miran errores, CPU y reinicios. Este proyecto existe por un caso en que nada de eso se mueve:
se manda, el otro lado contesta que sí, y no pasa nada más.

## Decisión
**Dos objetivos, los dos sobre lo aceptado.**

| Objetivo | Meta | Se mide |
|---|---|---|
| Aceptar | 99.5 % sin error nuestro | Peticiones de trabajo contestadas con 5xx, entre todas |
| Confirmar | 99 % en 30 s | Confirmadas en 30 s o menos, entre las **aceptadas** 30 s antes |

El divisor importa. Lo que nunca se confirma no aparece en ningún histograma de demoras: si se divide entre lo
confirmado, el día que no llega casi nada el tablero dice 100 %.

**Una alarma principal: la edad de la más vieja sin confirmar.** Más de 60 s (el doble de lo prometido) durante 30 s. Se
lee de la base cada vez que Prometheus pregunta, no de un contador: así también crece cuando los despachadores están
muertos, que es cuando un contador de «enviados» se queda quieto y nadie lo nota. Las apartadas no cuentan para esa edad:
esperan a una persona y tienen su propia alarma. Si contaran, una sola dejaría ésta encendida y taparía a las demás.

**Las de presupuesto avisan por velocidad**, con dos ventanas: una larga para no despertar por un parpadeo y una corta para
no despertar por algo que ya pasó.

**Toda alarma cumple tres cosas**, y las tres se prueban: suena con una serie inventada que la debe hacer sonar, mira una
medida que el servicio sí publica, y dice qué hacer en una sección que existe en el RUNBOOK.

## Lo que se encontró al probarlas
Un contador que aparece con el primer caso nace valiendo 1. Para Prometheus nunca subió, así que `increase()` da cero y la
alarma se pierde justo el primero. Los contadores que vigila una alarma existen en cero desde el arranque.

## Lo que no alarma, a propósito
Un envío que falla (se reintenta solo), un pod que se reinicia, la CPU. Si de verdad estorban, se nota en la edad de la
más vieja.

## Consecuencias
- Los contadores viven en cada pod: lo contado entre la última lectura y su muerte se pierde. Para avisar da igual. Para
  decir «se cumplió» no se usan: el laboratorio lo calcula de las cuentas.
- Falta a quién avisarle: en el laboratorio las alarmas se ven en Prometheus, no hay Alertmanager ni guardia.
- Un presupuesto mensual no se puede demostrar en un clúster que vive 25 minutos. De esas cuatro alarmas, en el
  laboratorio suena una (aceptar, la rápida); las otras tres están probadas sólo con series inventadas.
