# Seguridad · Acuse

## Reportar una vulnerabilidad

Escribe a **christianescamilla15@gmail.com** con el asunto «Seguridad: Acuse». Respondo en 72 horas hábiles y
publico el arreglo con su aviso. Por favor no abras un issue público para vulnerabilidades.

## Alcance

- **La demo** no tiene autenticación ni separa clientes, y sus canales están simulados.
- **El servicio** sí comprueba quién confirma un pago (HMAC con la huella de lo guardado), pero todavía no autentica a
  quien lo pide (ver README, «Lo que no es»).

No expongas ninguno de los dos a terceros tal cual. Sí cuentan como vulnerabilidad: ejecución de código, lectura de
archivos fuera de `web/` a través del tablero, inyección en el tablero (HTML/JS), cualquier forma de marcar una entrega
como `ACUSADO` sin un acuse válido y cualquier forma de leer la llave de los acuses.

## Qué revisa cada cambio

| Revisión | Herramienta | Bloquea |
|---|---|---|
| Análisis estático (Python y el JavaScript del tablero) | CodeQL + Semgrep | sí (Semgrep) |
| Dependencias, Dockerfile y configuración | Trivy | sí, en CRITICAL/HIGH con arreglo publicado |
| Secretos en toda la historia | gitleaks | sí |
| Datos de terceros | revisión de confidencialidad | sí |
| Inventario de componentes | SBOM (syft, SPDX) | no: se publica con cada versión |
| Imagen de producción | job `imagen`: Python 3.12, usuario no root, sin herramientas de pruebas | sí |

Cada revisión debe probar que analizó algo (archivos o paquetes > 0); un reporte vacío cuenta como fallo.
Las excepciones viven en `.trivyignore`, cada una con fecha de vencimiento y motivo; las supresiones de Semgrep van
en el código con su motivo (hoy una: el escape HTML del tablero, `web/app.js`).
