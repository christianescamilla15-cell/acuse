# Arquitectura · Acuse

Modelo C4: contexto → contenedores → componentes. Los diagramas son texto (Mermaid) y se versionan con el código.
Las capas del último nivel no son un dibujo: `tests/test_arquitectura.py` recorre los imports y falla si alguien
las cruza.

Hay dos cosas en este repositorio y comparten el dominio: **el tablero** (secciones 1 a 5), un proceso que recorre el
modelo en tres minutos, y **el servicio** (sección 6), que acepta trabajos por HTTP, los manda de verdad y corre en
Kubernetes. Los ADR y algunos comentarios le dicen «la demo» al tablero, que fue la primera. La que está publicada es
otra: `demo/`, una página estática que enseña historias que corrió el servicio y no se conecta con nada.

## 1. Contexto

Acuse se para entre quien produce liquidaciones y quien debe recibirlas, y sólo da una entrega por hecha cuando el
receptor la confirma. En esta implementación el productor y los receptores están **simulados** (endpoints
`/api/simular/*` y canales en memoria): lo que se demuestra es el protocolo de acuse, no el transporte.

```mermaid
C4Context
  title Contexto · Acuse
  Person(operador, "Operador de liquidaciones", "Mira el tablero: lo enviado, lo confirmado y la brecha entre ambos")
  System(acuse, "Acuse", "Enruta liquidaciones por reglas explícitas, las entrega por canales y exige acuse del receptor")
  System_Ext(productor, "Productor de liquidaciones", "Genera los trabajos a entregar (simulado: /api/simular/corrida)")
  System_Ext(receptor, "Receptores", "Confirman lo que recibieron, con actor (simulados: canales síncrono, asíncrono y por lote)")
  Rel(operador, acuse, "Consulta y provoca escenarios", "HTTPS")
  Rel(productor, acuse, "Entrega trabajos", "llamada en proceso")
  Rel(acuse, receptor, "Envía o deposita", "canal")
  Rel(receptor, acuse, "Acusa recibo", "devolución con actor")
```

## 2. Contenedores

Un solo proceso y una sola imagen (`Dockerfile`): la API sirve también el tablero, del mismo origen.

```mermaid
C4Container
  title Contenedores · Acuse
  Person(operador, "Operador de liquidaciones")
  System_Boundary(b, "Acuse (una imagen, un proceso)") {
    Container(tablero, "Tablero", "HTML + CSS + JavaScript sin compilación (web/)", "Pinta los dos números, la brecha por canal y las corridas; servido en «/»")
    Container(api, "API", "Python 3.12 · FastAPI · uvicorn (acuse/)", "Ruteo, envío, acuse, conciliación y cifras control; contrato en docs/api/openapi.json")
    ContainerDb(bd, "Base de datos", "SQLite · SQLAlchemy 2", "Entregas, corridas y bitácora append-only; en memoria o en archivo (ACUSE_BD)")
    Container(buzones, "Buzones de los canales", "Memoria del proceso", "Lo depositado por los canales asíncrono y por lote, hasta que el receptor lo lee")
  }
  Rel(operador, tablero, "Usa", "HTTPS")
  Rel(tablero, api, "Lee y simula", "JSON /api, mismo origen")
  Rel(api, bd, "Lee y escribe", "SQL")
  Rel(api, buzones, "Deposita y consume", "en proceso")
```

## 3. Componentes de la API

```mermaid
C4Component
  title Componentes · API de Acuse
  Container_Boundary(api, "API (acuse/)") {
    Component(http, "Endpoints HTTP", "acuse/api/app.py · FastAPI", "Esquemas estrictos de entrada, errores con motivo, tablero sin tapar la API")
    Component(demo, "Escenario sembrado", "acuse/demo.py", "Reglas, canales y los 30 trabajos deterministas de la demo")
    Component(orq, "Orquestador", "acuse/orquestador.py", "Corridas: enruta, envía, registra; idempotencia por trabajo+referencia; SIN_INSUMO")
    Component(conc, "Conciliador", "acuse/conciliador.py", "Brecha por canal, vencimientos, resumen con los dos números y conciliación de lotes")
    Component(ruteo, "Enrutador", "acuse/ruteo.py", "Reglas declaradas por prioridad; sin canal por omisión")
    Component(estados, "Máquina de estados", "acuse/estados.py", "Tabla (estado, evento) → estado; toda transición pasa por aquí")
    Component(cifras, "Cifras control", "acuse/cifras.py", "Conteo, suma en Decimal y hash por fila con llave estable")
    Component(modelo, "Modelo", "acuse/modelo.py", "Entrega, Trabajo, ReglaRuteo, Brecha; tiempo absoluto (UTC)")
    Component(canales, "Canales", "acuse/canales/", "Contrato y registro; síncrono, asíncrono y por lote (simulados)")
    Component(pers, "Persistencia", "acuse/persistencia.py · SQLAlchemy", "ORM, FechaUTC, índice único de idempotencia")
  }
  ContainerDb(bd, "SQLite", "memoria o archivo")
  Rel(http, orq, "procesar / registrar_acuse")
  Rel(http, conc, "brechas / resumen / marcar_vencidas")
  Rel(http, cifras, "cifras del lote depositado")
  Rel(http, demo, "siembra y genera trabajos")
  Rel(orq, ruteo, "resolver")
  Rel(orq, canales, "enviar + validar_resultado")
  Rel(orq, estados, "siguiente()")
  Rel(conc, estados, "siguiente()")
  Rel(conc, cifras, "conciliar_cifras")
  Rel(orq, pers, "entregas, corridas, eventos")
  Rel(conc, pers, "consultas agregadas")
  Rel(pers, bd, "SQL")
```

## 4. Capas (verificadas por `tests/test_arquitectura.py`)

| Capa | Módulos | Puede importar | Terceros permitidos |
|---|---|---|---|
| dominio | `modelo`, `estados`, `ruteo`, `cifras` | sólo el dominio | ninguno (biblioteca estándar) |
| canales | `canales`, `canales.sincrono`, `canales.asincrono`, `canales.lote` | dominio | ninguno |
| infraestructura | `persistencia` | dominio | SQLAlchemy |
| aplicación | `orquestador`, `conciliador` | dominio, canales, infraestructura | SQLAlchemy |
| composición | `demo` | dominio, canales | ninguno |
| presentación | `api`, `api.app` | todas | FastAPI, Pydantic, Starlette, SQLAlchemy |

Las del servicio (`acuse/servicio/`) usan el mismo dominio y la misma persistencia, y no tocan ni los canales simulados
ni el orquestador de la demo:

| Capa | Módulos | Puede importar | Terceros permitidos |
|---|---|---|---|
| dominio | `ajustes`, `corte`, `mensajes`, `firma` | dominio | ninguno (biblioteca estándar) |
| infraestructura | `base`, `tablas`, `esquema`, `migraciones` | dominio, infraestructura | SQLAlchemy, Alembic |
| transacciones | `libro` | dominio, infraestructura | SQLAlchemy |
| salida | `envio` | dominio | httpx2 |
| procesos | `medidas`, `api`, `despachador`, `__main__` | todas las anteriores | la de cada uno |

Un módulo nuevo sin capa asignada también hace fallar la prueba. Y `laboratorio/`, que comprueba al servicio, no importa
nada de `acuse`: quien revisa si se perdió dinero no puede usar las cuentas del revisado.

## 5. La entrega como máquina de estados

Tabla completa (19 transiciones válidas y 17 inválidas, todas probadas) en `acuse/estados.py` y
`tests/test_maquina_estados.py`; decisiones en [ADR 0004](../adr/0004-maquina-de-estados-por-eventos.md) y
[ADR 0012](../adr/0012-a-que-acuse-se-le-cree.md).

```mermaid
stateDiagram-v2
  [*] --> PENDIENTE
  PENDIENTE --> RECHAZADO: SIN_RUTA
  PENDIENTE --> FALLIDO: FALLA_CANAL
  PENDIENTE --> ENVIADO: DEPOSITO
  PENDIENTE --> ACUSADO: ACUSE_INMEDIATO
  ENVIADO --> ACUSADO: ACUSE_RECEPTOR
  FALLIDO --> ACUSADO: ACUSE_RECEPTOR (llegó, aunque no se oyera)
  ENVIADO --> SIN_ACUSE: VENCIMIENTO
  RECHAZADO --> ENVIADO: reintento (mismos eventos de despacho)
  FALLIDO --> ENVIADO: reintento
  SIN_ACUSE --> ENVIADO: reintento
  ACUSADO --> [*]
```

## 6. El servicio

Cada recuadro es un espacio de Kubernetes cerrado por omisión; cada flecha es una regla de red con nombre. Éstos son los
caminos de un pago. Además, las bases, su operador y Prometheus hablan con la API de Kubernetes, y el operador con todas
las bases.

```mermaid
flowchart LR
  cliente([Cliente]) -->|"POST /v1/trabajos<br/>firmado, clave por trabajo"| api

  subgraph acuse [acuse]
    api["API<br/>3 réplicas"]
    dn["Despachador<br/>banco-norte ×2"]
    ds["Despachador<br/>banco-sur ×2"]
    bd[("PostgreSQL<br/>1 primaria + 2 réplicas<br/>entregas · salidas · eventos")]
    api -->|"entrega + pendiente<br/>en una transacción"| bd
    dn -->|"toma prestado un lote"| bd
    ds --> bd
  end

  subgraph norte [banco-norte · ajeno]
    bn["Banco"] --> bbn[("su base")]
  end
  subgraph sur [banco-sur · ajeno]
    bs["Banco"] --> bbs[("su base")]
  end

  dn -->|"POST, misma clave<br/>en cada intento"| bn
  ds --> bs
  bn -->|"acuse firmado con su llave:<br/>la huella de lo que guardó"| api
  bs --> api

  subgraph observatorio [observatorio]
    prom["Prometheus"] --> graf["Grafana"]
  end
  prom -.->|"/metrics cada 5 s"| acuse
```

**Una entrega, de principio a fin.** La raya que importa es la última: hasta ahí, todo lo que sabe Acuse es que mandó.

```mermaid
sequenceDiagram
  participant C as Cliente
  participant A as API
  participant B as Base
  participant D as Despachador
  participant R as Banco
  C->>A: trabajo + clave, firmados con su llave
  A->>B: entrega y pendiente, juntos
  B-->>A: escrito en dos nodos
  A-->>C: 202 aceptado
  D->>B: toma un lote por 20 s
  D->>R: manda (sin nada bloqueado en la base)
  R-->>D: 202 «recibido»
  D->>B: ENVIADO; vence en 10 s
  Note over R: si se muere aquí, lo recibido no existe<br/>y nadie recibió un error
  R->>R: lo guarda
  R->>A: acuse con la huella de lo guardado
  A->>B: ACUSADO, se cierra el pendiente
```

| Pregunta | Respuesta |
|---|---|
| ¿Y si se muere el despachador con un lote tomado? | Vence el arriendo y lo toma otro ([ADR 0008](../adr/0008-arriendo-y-reenvio.md)) |
| ¿Y si el banco dijo que sí y lo perdió? | Vence el plazo del acuse y se manda lo mismo, con la misma clave |
| ¿Y si lo perdido era sólo la respuesta? | Le llega dos veces; reconoce la clave y abona una |
| ¿Y si se muere la base? | Asume el mando otra que tenga todo lo confirmado ([ADR 0007](../adr/0007-postgresql-y-bandeja-de-salida.md)); mientras tanto, 503 de inmediato ([ADR 0011](../adr/0011-contestar-que-no-de-inmediato.md)) |
| ¿Y si todo contesta bien y nada llega? | Suena por la edad de la más vieja, no por errores ([ADR 0009](../adr/0009-objetivos-y-alarmas.md)) |
| ¿Y si alguien pide a nombre de otro, o le cambia la clave a un pago que vio pasar? | No pasa: cada cliente firma la petición completa con su llave ([ADR 0014](../adr/0014-quien-pide-un-pago.md)) |
| ¿Y si un banco confirma lo de otro? | No cuenta: cada uno firma con su llave y sólo confirma lo que se le mandó ([ADR 0012](../adr/0012-a-que-acuse-se-le-cree.md)) |
| ¿Y si deja de contestar Kubernetes? | Nada: ningún pago pasa por él, y las bases se preguntan entre ellas si siguen ahí ([ADR 0007](../adr/0007-postgresql-y-bandeja-de-salida.md)) |

Cómo se levanta y se rompe: [plataforma/README.md](../../plataforma/README.md).

## 7. Decisiones

[`docs/adr/`](../adr/): 0001 registrar decisiones · 0002 acuse verificable del receptor · 0003 ruteo explícito ·
0004 máquina de estados por eventos · 0005 cifras control con oráculo independiente · 0006 SQLite como
persistencia de la demo · 0007 PostgreSQL y bandeja de salida · 0008 arriendo y reenvío · 0009 objetivos y alarmas ·
0010 dos pilas de Terraform y lo que no cubren · 0011 con la base caída, contestar que no de inmediato ·
0012 a qué acuse se le cree · 0013 lo que necesita de AWS, y lo que un emulador no puede demostrar ·
0014 quién pide un pago.
