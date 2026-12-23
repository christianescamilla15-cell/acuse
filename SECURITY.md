# Seguridad · Acuse

## Reportar una vulnerabilidad

Escribe a **christianescamilla15@gmail.com** con el asunto «Seguridad: Acuse». Respondo en 72 horas hábiles y
publico el arreglo con su aviso. Por favor no abras un issue público para vulnerabilidades.

## Alcance

- **La demo publicada** (`demo/`) es una página estática: no recibe ni guarda nada, y su política de contenido no la deja
  hablar con otros sitios.
- **El tablero** (`web/` y `acuse/api/`) no tiene autenticación ni separa clientes, y sus canales están simulados.
- **El servicio** sí comprueba quién confirma un pago: cada banco firma con su propia llave (HMAC) la huella de lo que
  guardó, y sólo puede confirmar lo que se le mandó a él. Todavía no autentica a quien pide el pago, ni a la persona que
  reabre o cierra una entrega apartada: su nombre queda escrito, pero nadie lo comprueba (ver README, «Lo que no es»).

No expongas el tablero ni el servicio a terceros tal cual. Sí cuentan como vulnerabilidad: ejecución de código, lectura de
archivos fuera de `web/` a través del tablero, inyección en el tablero (HTML/JS), cualquier forma de marcar una entrega
como `ACUSADO` sin un acuse válido de quien la recibió y cualquier forma de leer la llave de un banco.

## Qué revisa cada cambio

| Revisión | Herramienta | Bloquea |
|---|---|---|
| Análisis estático (Python y el JavaScript del tablero y de la demo) | CodeQL + Semgrep | sí (Semgrep) |
| Dependencias | Trivy | sí, en CRITICAL/HIGH con arreglo publicado |
| Dockerfile, Terraform y los tres charts ya rendidos | Trivy | sí, en CRITICAL/HIGH |
| Secretos en toda la historia | gitleaks | sí |
| Datos de terceros | revisión de confidencialidad | sí |
| Inventario de componentes | SBOM (syft, SPDX) | no: se publica con cada versión |
| Imagen de producción | job `imagen`: Python 3.12, usuario no root, sin herramientas de pruebas | sí |

Cada revisión debe probar que analizó algo (archivos o paquetes > 0); un reporte vacío cuenta como fallo. A la de
infraestructura se le dice además qué tenía que haber visto: un chart que no se deja leer se salta en silencio.
Las excepciones viven en `.trivyignore`, cada una con fecha de vencimiento y motivo; las supresiones de Semgrep van
en el código con su motivo (hoy una: el escape HTML del tablero, `web/app.js`).
