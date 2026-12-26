# Acuse en AWS

Lo que haría falta para sacar a Acuse del laboratorio: red, base, clúster, permisos, llaves, respaldos y avisos. Las
decisiones, el costo y lo que **no** está demostrado, en el [ADR 0013](../../docs/adr/0013-la-nube-en-terraform.md).

```
estado/          pila 1: dónde vive el estado de Terraform. Se aplica una vez
nube/            pila 2: todo lo demás, y sus pruebas (nube.tftest.hcl)
ensayo.py        crea y destruye las dos contra un AWS emulado
sabotajes.py     quita cada defensa y exige que una prueba lo note
```

## Ensayarla, sin cuenta ni costo

Hace falta Terraform 1.17 y Python 3.12. Desde la raíz del repositorio:

```bash
terraform -chdir=plataforma/aws/nube init -backend=false
terraform -chdir=plataforma/aws/nube test

python plataforma/aws/sabotajes.py                        # alrededor de un minuto

pip install -r plataforma/aws/requisitos-ensayo.txt
python plataforma/aws/ensayo.py                           # unos minutos: el proveedor espera como si fuera AWS
```

El ensayo arma su propio ambiente con credenciales inventadas y no lee `~/.aws`: no puede tocar una cuenta tuya.

## Aplicarla de verdad

Cuesta unos 925 dólares al mes encendida. Con credenciales de la cuenta:

```bash
cuenta=$(aws sts get-caller-identity --query Account --output text)
terraform -chdir=plataforma/aws/estado init
terraform -chdir=plataforma/aws/estado apply -var "cubeta=acuse-estado-$cuenta"

export TF_VAR_bancos='{"banco-norte": {"direcciones": ["203.0.113.10/32"]}}'
export TF_VAR_llaves_acuses="{\"banco-norte\": \"$(openssl rand -hex 32)\"}"
export TF_VAR_llaves_clientes="{\"tienda\": \"$(openssl rand -hex 32)\", \"operacion\": \"$(openssl rand -hex 32)\"}"
export TF_VAR_administradores="[\"arn:aws:iam::$cuenta:role/plataforma\"]"
export TF_VAR_correo_avisos=guardia@example.com

terraform -chdir=plataforma/aws/nube init -backend-config="bucket=acuse-estado-$cuenta" -backend-config="region=mx-central-1"
terraform -chdir=plataforma/aws/nube plan -out=plan
terraform -chdir=plataforma/aws/nube apply plan
```

`direcciones_de_salida` son las que cada banco tiene que dejar pasar de su lado.

**Destruirla es a propósito difícil.** La base, el clúster y los respaldos tienen seguro. `-var desechable=true` los quita,
y es lo que usa el ensayo.
