# Cambios

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) · versiones [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Cambia para quien lo usa
- Cada cliente firma lo que pide con su propia llave, y reabrir o cerrar una entrega apartada tiene la suya (`operacion`).
  Sin `ACUSE_LLAVES_CLIENTES` la API no arranca. Para actualizar, primero firman los clientes y después se cambia el
  servicio: la versión anterior ignora los encabezados (ADR 0014).
- Un cliente sólo consulta lo que él pidió. Lo aceptado antes de este cambio lo consulta `operacion`.

### Agregado
- Una llave se puede cambiar sin que ninguna petición se quede fuera: mientras tanto valen la vieja y la nueva.
- `laboratorio/cliente.py`, el ejemplo de cómo firma un cliente.
- Lo que Acuse necesita de AWS (`plataforma/aws/`): red sin salida a internet más que a los bancos, PostgreSQL en dos
  zonas, clúster privado, una identidad por proceso, llaves en Secrets Manager, respaldos que se restauran solos cada
  semana para probarlos, y avisos, también de gasto (ADR 0013).
- Un ensayo que lo crea y lo destruye contra un AWS emulado, menos once piezas que el emulador no conoce, y 14 sabotajes
  que las pruebas de Terraform tienen que notar. Los dos corren en el CI.

## [1.0.0] · 2026-12-23

Hasta aquí era una demostración del modelo. Ahora es también un servicio que acepta trabajos, los manda por la red y no
los da por entregados hasta que el receptor confirma lo que guardó.

### Agregado
- El servicio (`acuse/servicio/`): API, despachadores y migraciones sobre PostgreSQL, con el contrato en
  `docs/api/servicio.json`. Una sola transacción para aceptar, arriendo para mandar, reenvío hasta que confirmen y acuse
  firmado con la huella de lo guardado (ADR 0007 y 0008). Cada banco firma con su propia llave y sólo confirma lo suyo
  (ADR 0012).
- Lo que un banco nunca va a aceptar se aparta: una persona lo reabre o lo cierra, con su nombre.
- La plataforma (`plataforma/`): un clúster desechable y todo lo que corre en él, en dos pilas de Terraform con sus
  pruebas y tres charts. Red cerrada por omisión, nivel `restricted`, tres instancias de base con réplica síncrona
  (ADR 0010).
- Objetivos, alarmas y tablero (`plataforma/observabilidad/`), con cada alarma probada sonando (ADR 0009).
- El laboratorio (`laboratorio/`): bancos simulados que contestan que sí y guardan después, carga constante, ocho fallas
  provocadas y un cuadre de tres cuentas al centavo que se prueba a sí mismo. Corre completo en `plataforma.yml`.
- Un cortacircuitos en la API: con la base caída contesta 503 en el momento, en vez de dejar colgadas las peticiones, que
  fue lo que enseñó la primera corrida del laboratorio (ADR 0011).
- La evidencia de una corrida (`docs/evidencia/`), con su gráfica. Una prueba revisa que las cifras del README y la
  gráfica sean las de esa corrida.
- 144 historias de dos muertes seguidas, sin perder ni duplicar un pago; el mismo recorrido con un emisor que se conforma
  con un 202 pierde 17.
- La demo publicada (`demo/`): eliges qué se cae y en qué momento, y ves quién pierde el pago. Enseña esas 144 historias,
  grabadas del servicio; en cada cambio, un navegador la recorre y la compara con él. En español y en inglés.
- El CI prueba candados y carreras contra PostgreSQL, y revisa la plataforma sin clúster.

### Cambiado
- `httpx` pasa a `httpx2` en pruebas y servicio: es la que recomienda Starlette para su cliente de pruebas.
- La imagen tiene dos etapas finales: el producto (la de siempre) y los bancos simulados (`--target laboratorio`).
- El README presenta el servicio, en español y en inglés. La explicación del modelo y el guion del tablero pasan a
  `docs/modelo.md`. El tablero, que era la demo publicada, ahora sólo corre en la máquina de quien lo prueba.
- Un acuse del receptor también vale sobre una entrega `FALLIDO`: que no se oyera su respuesta no quiere decir que no le
  llegó (ADR 0012).

## [0.2.0] · 2026-11-24

### Agregado
- Cifras control por lote (`acuse/cifras.py`): conteo, suma en Decimal y hash por fila con la referencia como llave
  estable; conciliación de lote con diferencias clasificadas; `GET /api/lotes/{lote}/cifras`.
- Máquina de estados explícita por eventos (`acuse/estados.py`); todo cambio de estado pasa por ella.
- Contrato OpenAPI versionado (`docs/api/openapi.json`), probado en proceso con Schemathesis.
- CI (pruebas, golden, contrato, imagen construida y arrancada) y seguridad (CodeQL, Semgrep, Trivy, gitleaks, SBOM).

### Corregido
- El plazo de acuse se medía en horas de pared con fechas de la misma zona: vencía una hora antes o después el día
  del cambio de horario. Ahora se mide en tiempo absoluto y una fecha sin zona es un error.
- Un trabajo repetido en la misma corrida se reintentaba en la misma pasada (dos envíos, dos fallidos contados).
- La API coaccionaba entradas fuera de contrato (`{"incluir_sin_ruta": 0}`, `{"n": false}`); `avance_s` sin tope
  devolvía 500; un GET a un endpoint POST respondía 404 en vez de 405.

### Cambiado
- La imagen sólo instala dependencias de ejecución con versión exacta; pytest y httpx pasan a `requirements-dev.txt`.
- Los ADR pasan de `docs/decisiones/` a `docs/adr/` (0002 y 0003).

## [0.1.0] · 2026-08-21

- Primera versión: orquestador con acuse verificable, ruteo explícito, canales síncrono, asíncrono y por lote,
  conciliador y tablero.
