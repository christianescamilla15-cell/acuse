# Seguridad · Acuse

## Reportar una vulnerabilidad

Escribe a **christianescamilla15@gmail.com** con el asunto «Seguridad: Acuse». Respondo en 72 horas hábiles y
publico el arreglo con su aviso. Por favor no abras un issue público para vulnerabilidades.

## Alcance

- **La demo publicada** (`demo/`) es una página estática: no recibe ni guarda nada, y su política de contenido no la deja
  hablar con otros sitios.
- **El tablero** (`web/` y `acuse/api/`) no tiene autenticación ni separa clientes, y sus canales están simulados.
- **El servicio** comprueba quién pide un pago y quién lo confirma. Cada cliente y cada banco firman con su propia llave
  (HMAC); un cliente sólo ve lo suyo y un banco sólo confirma lo que se le mandó. No comprueba qué persona reabre o cierra
  una entrega apartada, no limita cuánto pide cada quien y no trae TLS (ver README, «Lo que no es»).

No expongas el tablero ni el servicio a terceros tal cual. Sí cuentan como vulnerabilidad: ejecución de código, lectura de
archivos fuera de `web/` a través del tablero, inyección en el tablero (HTML/JS), cualquier forma de pedir un
pago o ver el de otro sin su llave, de marcar una entrega como `ACUSADO` sin un acuse válido de quien la recibió, y de
leer la llave de un cliente o de un banco.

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
