# ADR 0014 · Quién pide un pago

- Estado: aceptada · Fecha: 2026-12-26 · Completa la [0012](0012-a-que-acuse-se-le-cree.md)

## Contexto
La [0012](0012-a-que-acuse-se-le-cree.md) cerró un lado: sólo confirma un pago el banco al que se le mandó. El otro seguía
abierto. Cualquiera que llegara a la API podía pedir un pago, ver el de otro, y reabrir o cerrar uno apartado con el
nombre que se le ocurriera. La red cerrada lo hacía difícil, no imposible.

## Decisión
- **El cliente firma igual que el banco:** HMAC-SHA256 con una llave propia y la hora adentro. Un solo mecanismo que
  revisar. Dice quién es en `Acuse-Cliente` y firma en `Acuse-Firma`.
- **Firma todo lo que decide un pago:** el método, la ruta, la clave de idempotencia y el cuerpo. Si sólo firmara el
  cuerpo, quien viera pasar una petición podría cambiarle la clave y hacer dos pagos de uno. Repetirla tal cual no hace
  nada nuevo, porque la clave es la misma.
- **Pedir y operar son dos llaves.** `operacion` reabre, cierra y ve todo, pero no puede pedir pagos. Un cliente pide los
  suyos y no puede reabrirlos.
- **Cada cliente ve sólo lo suyo.** Lo de otro se contesta como si no existiera (404). Una clave que ya usó otro recibe el
  mismo mensaje que un descuido propio, y un nombre desconocido, el mismo que una firma mala. Ninguna respuesta dice
  quién más está ni qué pidió.
- **Dos llaves mientras se cambia de una a otra,** en renglones aparte: ninguna petición se queda fuera. El servicio lo
  permite también para un banco. En esta plataforma no se usa con ellos, porque el banco simulado saca su llave de la
  misma variable.
- **Sin llaves, la API no arranca.** Contestaría 401 a todo, o peor, alguien quitaría la revisión para salir del paso.

## Qué se descartó
- **Una clave fija en un encabezado.** Es lo más común y lo más fácil de usar, pero viaja en cada petición: basta con que
  quede en una bitácora para que sirva a quien la lea. La firma no lleva la llave.
- **OAuth 2.0.** Es lo que pondría si los clientes fueran muchos o de fuera. Para dos o tres sistemas propios agrega un
  servidor más que tiene que estar arriba para aceptar un pago.
- **Certificados de cliente (mTLS).** Prueban quién abrió la conexión, no qué pidió, y se pierden en el primer
  intermediario que la cierre. Sirven además de esto, no en su lugar.
- **RFC 9421, el estándar para firmar mensajes HTTP.** Es lo que usaría en un contrato con terceros. Aquí se firman
  siempre las mismas cuatro cosas, y esto cabe en diez líneas de cualquier lenguaje.
- **Una clave de idempotencia por cliente** en lugar de una para todos. Es mejor, y todavía no se puede: hay que cambiar
  una restricción de la base, y entonces la versión anterior ya no podría trabajar sobre ella. Las migraciones sólo
  agregan ([ADR 0007](0007-postgresql-y-bandeja-de-salida.md)). El costo es que dos clientes que eligen la misma clave
  chocan: el segundo recibe un 422 y no se paga nada de más. Con un UUID no pasa.

## Consecuencias
- **Actualizar tiene un orden:** primero firman los clientes, que la versión anterior ignora los encabezados, y después se
  cambia el servicio. Al revés, todos reciben 401 hasta que firmen; no se pierde nada, porque repiten con la misma clave.
- Lo aceptado antes no tiene dueño. Sólo `operacion` lo consulta, y repetirlo igual sigue siendo seguro.
- Agregar un cliente es agregar su llave.
- Los relojes tienen que ir parejos: una firma con más de cinco minutos de diferencia no vale.

## Lo que esto NO resuelve
- **No sabe qué persona está detrás de `operacion`.** El nombre que se escribe al reabrir o cerrar lo pone quien tiene la
  llave. Para eso hace falta el directorio de la empresa.
- **No cifra.** La firma evita que alguien cambie o invente una petición, no que la lea: afuera del clúster hace falta TLS.
- **No limita cuánto pide cada quien.**
