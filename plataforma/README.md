# La plataforma

El servicio completo en un clúster de tu máquina: tres réplicas de la API, dos despachadores para cada banco, PostgreSQL
con dos réplicas, dos bancos simulados, Prometheus y Grafana. Se levanta con dos `apply`, se rompe con un comando y se
tira con otro. No necesita cuenta de nube ni cuesta nada.

```
cluster/          pila 1: el clúster (kind)
servicios/        pila 2: todo lo que corre adentro, y sus pruebas sin clúster (pila.tftest.hcl)
charts/           basedatos · acuse · banco
observabilidad/   alarmas, sus pruebas y el tablero
aws/              lo que haría falta para sacarlo de aquí: ver aws/README.md
```

## Levantarla

Hace falta Docker (con unos 8 GB libres para él), Terraform 1.17, `kubectl`, `helm` y Python 3.12. Desde la raíz del
repositorio:

```bash
version=$(git rev-parse --short HEAD)
docker build -t acuse:$version .
docker build -t acuse-banco:$version --target laboratorio .

terraform -chdir=plataforma/cluster init
terraform -chdir=plataforma/cluster apply -var "imagenes=[\"acuse:$version\", \"acuse-banco:$version\"]"

export KUBECONFIG=$(terraform -chdir=plataforma/cluster output -raw kubeconfig)
export TF_VAR_kubeconfig=$KUBECONFIG
export TF_VAR_contexto=$(terraform -chdir=plataforma/cluster output -raw contexto)
export TF_VAR_version_acuse=$version TF_VAR_version_banco=$version
export TF_VAR_llaves_acuses="{\"banco-norte\": \"$(openssl rand -hex 32)\", \"banco-sur\": \"$(openssl rand -hex 32)\"}"
export TF_VAR_llaves_clientes="{\"tienda\": \"$(openssl rand -hex 32)\", \"operacion\": \"$(openssl rand -hex 32)\"}"

terraform -chdir=plataforma/servicios init
terraform -chdir=plataforma/servicios apply
```

| | |
|---|---|
| Pedir un trabajo | `http://localhost:30080/v1/trabajos` (contrato: [docs/api/servicio.json](../docs/api/servicio.json)) |
| Tablero | http://localhost:30030/d/acuse |
| Alarmas | http://localhost:30090/alerts |

Cada petición va firmada con la llave de quien pide. [`laboratorio/cliente.py`](../laboratorio/cliente.py) enseña cómo, en
diez líneas:

```bash
pip install -r requirements.txt
python - <<'FIN'
import json, os, time
import httpx2
from laboratorio.cliente import Firmante

llave = json.loads(os.environ["TF_VAR_llaves_clientes"])["tienda"].encode()
pago = {"referencia": "LIQ-1", "importe": "1520.75", "moneda": "MXN", "atributos": {"destino": "NORTE"}}
with httpx2.Client(base_url="http://localhost:30080", auth=Firmante("tienda", llave)) as tienda:
    aceptado = tienda.post("/v1/trabajos", json=pago, headers={"Idempotency-Key": "prueba-0001"}).json()
    print(aceptado)          # {'entrega': '…', 'estado': 'PENDIENTE', 'canal': 'banco-norte', 'nueva': True}
    time.sleep(2)
    print(tienda.get(f"/v1/entregas/{aceptado['entrega']}").json())       # su historia, hasta que el banco confirma
FIN
```

## Romperla

```bash
python -m laboratorio.caos --salida evidencia            # unos 20 minutos
```

Manda 40 pagos por segundo y mientras tanto:

| Falla | Qué tiene que pasar |
|---|---|
| Muere una réplica de la API | Las otras dos siguen aceptando |
| Muere un despachador con envíos a medias | Al vencerse su turno, otro los termina |
| Muere el banco con pagos en memoria | Ya había dicho que sí; sin acuse, se le mandan otra vez |
| Muere la base primaria | Otra toma el mando con todo lo aceptado |
| Alguien borra a mano una regla de red | Los envíos se ven bien y aun así suena la alarma; Terraform dice qué falta y lo repone |
| Se despliega una versión que no arranca | No llega a atender a nadie y Helm regresa a la anterior |
| Se vacía el nodo de la base primaria | Entrega el mando antes de irse |
| Kubernetes deja de contestar 40 segundos | Nada se detiene, tampoco la base: ningún pago pasa por él |

Al final junta tres cuentas llevadas por separado —la del cliente, la de Acuse y la de cada banco, estas dos leídas con
`psql`— y exige que den lo mismo al centavo. También comprueba que lo que corre es lo que está escrito, en Terraform y
dentro del chart, que ninguna llave quedó en el estado y que cada banco tiene sólo la suya. Sale con error si algo de eso
no se cumple, y deja todo en `evidencia/`.

## Tirarla

```bash
terraform -chdir=plataforma/cluster destroy
rm -f plataforma/servicios/terraform.tfstate*            # describía un clúster que ya no existe
```

## Lo que no es

No es producción ni se ha aplicado en una nube. Lo que ya está escrito para AWS está en [aws/](aws/README.md), y lo que
falta, en el [ADR 0013](../docs/adr/0013-la-nube-en-terraform.md).
