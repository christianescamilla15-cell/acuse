"""Aplica de verdad las dos pilas de AWS contra un AWS emulado (moto), en esta máquina y sin cuenta de nadie.

    pip install -r plataforma/aws/requisitos-ensayo.txt
    python plataforma/aws/ensayo.py

Comprueba lo que un `plan` no puede: que todo se crea en orden, que aplicar otra vez no cambia nada, que el candado del
estado frena a un segundo `apply`, que ningún secreto quedó en el estado, que un cambio hecho a mano se nota, y que
`destroy` no deja nada. Sale con error si algo no se cumple.

Lo que no comprueba: el emulador contesta como AWS, pero no enciende máquinas ni hace valer permisos.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PUERTO = 5055
EMULADOR = f"http://127.0.0.1:{PUERTO}"
# Un dominio que no existe, con el emulador de intermediario: S3 Control antepone el número de cuenta al nombre, y así
# no hace falta que nadie lo resuelva. Si algo se saliera de aquí, tampoco llegaría a ningún lado.
AWS = "http://aws.ensayo"
REGION = "mx-central-1"
CUBETA = "acuse-estado-ensayo"
# El respaldo del estado habla con el emulador; el proveedor, también, por AWS_ENDPOINT_URL.
RESPALDO = [
    f"-backend-config={x}"
    for x in (
        f"bucket={CUBETA}",
        f"region={REGION}",
        "use_path_style=true",
        "skip_credentials_validation=true",
        "skip_requesting_account_id=true",
        "skip_metadata_api_check=true",
        "skip_region_validation=true",
    )
]
RUTAS_S3 = 'provider "aws" {\n  s3_use_path_style = true\n}\n'
# Lo que el emulador no conoce se apaga aquí, no en la pila. Lo cubre `terraform test`, que sólo revisa lo que se
# pediría.
SIN_EMULADOR = (
    "aws_backup_selection.base",
    "aws_backup_restore_testing_plan.base",
    "aws_backup_restore_testing_selection.base",
    "aws_backup_vault_notifications.este",
    "aws_budgets_budget.mes",
    "aws_eks_access_entry.administra",
    "aws_eks_access_policy_association.administra",
    "aws_eks_pod_identity_association.proceso",
    "aws_eks_addon.red",
    "aws_eks_addon.identidad",
    "aws_eks_addon.pieza",
)
# Y lo que acepta y luego no devuelve. Terraform lo ve distinto y querría cambiarlo cada vez; cualquier otra diferencia
# sí tumba el ensayo.
LO_OLVIDA = {
    "aws_db_parameter_group.base": "parameter",
    "aws_eks_cluster.este": "upgrade_policy",
    "aws_eks_node_group.nodos": "remote_access, update_config",
    "aws_launch_template.nodos": "tag_specifications",
    "aws_vpc_security_group_ingress_rule.base": "description",
}


def adaptaciones(pila: str) -> str:
    """Lo que cambia para hablar con el emulador, como un archivo aparte: la pila que se prueba queda intacta."""
    if pila == "estado":
        return RUTAS_S3
    codigo = "".join(p.read_text(encoding="utf-8") for p in (AQUI / pila).glob("*.tf"))
    partes = [RUTAS_S3]
    for pieza in SIN_EMULADOR:
        cabeza = 'resource "{}" "{}" {{\n'.format(*pieza.split("."))
        por_llave = codigo.split(cabeza, 1)[1].lstrip().startswith("for_each")
        # Quien usa a otra pieza apagada pregunta por ella; con el nombre escrito, ya no.
        plan = '  restore_testing_plan_name = "ninguno"\n' if "testing_selection" in pieza else ""
        partes.append(f"{cabeza}  {'for_each = toset([])' if por_llave else 'count = 0'}\n{plan}}}\n")
    for pieza, datos in LO_OLVIDA.items():
        cabeza = 'resource "{}" "{}" {{\n'.format(*pieza.split("."))
        # EKS le crea un grupo de red al clúster y el emulador no lo dice. La regla se crea igual, apuntando a otro.
        grupo = "  referenced_security_group_id = aws_security_group.base.id\n" if "ingress_rule" in pieza else ""
        partes.append(f"{cabeza}{grupo}  lifecycle {{\n    ignore_changes = [{datos}]\n  }}\n}}\n")
    # Antes de borrar la bóveda, el proveedor pide la lista de copias, y el emulador no la da. Aquí nunca hubo copias.
    partes.append('resource "aws_backup_vault" "este" {\n  force_destroy = false\n}\n')
    return "".join(partes)


class Ensayo:
    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta
        self.fallas: list[str] = []
        self.llaves = {"banco-norte": secrets.token_hex(32), "banco-sur": secrets.token_hex(32)}
        self.clientes = {"tienda": secrets.token_hex(32), "operacion": secrets.token_hex(32)}
        # Un ambiente nuevo, no una copia: así es imposible que use las credenciales o los perfiles de quien lo corre.
        self.ambiente = {
            "PATH": os.environ["PATH"],
            "HOME": str(carpeta),
            "AWS_ENDPOINT_URL": AWS,
            "HTTP_PROXY": EMULADOR,
            "AWS_REGION": REGION,
            "AWS_ACCESS_KEY_ID": "ensayo",
            "AWS_SECRET_ACCESS_KEY": "ensayo",
            "AWS_EC2_METADATA_DISABLED": "true",
            "CHECKPOINT_DISABLE": "1",
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "TF_VAR_cubeta": CUBETA,
            "TF_VAR_desechable": "true",
            "TF_VAR_bancos": json.dumps(
                {
                    "banco-norte": {"direcciones": ["203.0.113.10/32"]},
                    "banco-sur": {"direcciones": ["198.51.100.0/28", "203.0.113.77/32"]},
                }
            ),
            "TF_VAR_llaves_acuses": json.dumps(self.llaves),
            "TF_VAR_llaves_clientes": json.dumps(self.clientes),
            "TF_VAR_administradores": json.dumps(["arn:aws:iam::123456789012:role/plataforma"]),
            "TF_VAR_correo_avisos": "guardia@example.com",
        }
        if "TF_PLUGIN_CACHE_DIR" in os.environ:
            self.ambiente["TF_PLUGIN_CACHE_DIR"] = os.environ["TF_PLUGIN_CACHE_DIR"]

    def terraform(self, pila: str, *orden: str, espera: int = 0) -> str:
        r = subprocess.run(
            ["terraform", f"-chdir={self.carpeta / pila}", *orden, "-no-color"],
            env=self.ambiente,
            capture_output=True,
            text=True,
        )
        if r.returncode != espera:
            print(r.stdout[-6000:], r.stderr[-6000:], sep="\n")
            sys.exit(f"terraform {orden[0]} ({pila}) salió con {r.returncode} y se esperaba {espera}")
        return r.stdout + r.stderr

    def revisa(self, que: str, bien: bool, detalle: str = "") -> None:
        print(f"{'ok ' if bien else 'MAL'}  {que}{f' · {detalle}' if detalle else ''}", flush=True)
        if not bien:
            self.fallas.append(que)

    def cliente(self, servicio: str):
        import boto3

        return boto3.client(
            servicio,
            endpoint_url=EMULADOR,
            region_name=REGION,
            aws_access_key_id="ensayo",
            aws_secret_access_key="ensayo",
        )

    def correr(self) -> None:
        for pila in ("estado", "nube"):
            shutil.copytree(
                AQUI / pila,
                self.carpeta / pila,
                ignore=shutil.ignore_patterns(".terraform", "*.tfstate*", "*.tftest.hcl"),
            )
            (self.carpeta / pila / "ensayo_override.tf").write_text(adaptaciones(pila))
        print(f"--   fuera del ensayo, porque el emulador no lo conoce: {', '.join(SIN_EMULADOR)}", flush=True)

        self.terraform("estado", "init", "-lockfile=readonly")
        self.terraform("estado", "apply", "-auto-approve")
        self.revisa("el estado tiene dónde vivir", CUBETA in self.terraform("estado", "output"))

        # «Nadie sin TLS» se crea bien, pero el emulador no lee las condiciones de una política y entiende «nadie».
        s3 = self.cliente("s3")
        s3.delete_bucket_policy(Bucket=CUBETA)

        self.terraform("nube", "init", "-lockfile=readonly", *RESPALDO)
        inicio = time.monotonic()
        salida = self.terraform("nube", "apply", "-auto-approve")
        creados = next(r for r in salida.splitlines() if r.startswith("Apply complete!"))
        self.revisa("todo se crea, en orden", "0 destroyed" in creados, f"{creados} {time.monotonic() - inicio:.0f} s")

        self.terraform("nube", "plan", "-detailed-exitcode")
        self.revisa("aplicar otra vez no cambia nada", True)

        crudo = b"".join(
            s3.get_object(Bucket=CUBETA, Key=v["Key"], VersionId=v["VersionId"])["Body"].read()
            for v in s3.list_object_versions(Bucket=CUBETA)["Versions"]
        ).decode()
        boveda = self.cliente("secretsmanager")
        guardados = {
            s["Name"]: boveda.get_secret_value(SecretId=s["Name"])["SecretString"]
            for s in boveda.list_secrets()["SecretList"]
            if s["Name"].startswith("acuse/")
        }
        clave = json.loads(guardados["acuse/base/conexion"])["uri"].split(":")[2].split("@")[0]
        self.revisa(
            "cada llave llegó a su secreto",
            json.loads(guardados["acuse/clientes"]) == self.clientes
            and all(guardados[f"acuse/acuses/{b}"] == k for b, k in self.llaves.items()),
        )
        todos = {**self.llaves, **self.clientes, "contraseña de la base": clave}
        visibles = [n for n, x in todos.items() if x in crudo]
        self.revisa(
            "ningún secreto quedó en el estado",
            len(crudo) > 50_000 and len(clave) == 40 and not visibles,
            f"{len(crudo) // 1024} KB revisados" + (f", visibles: {visibles}" if visibles else ""),
        )

        candado = "acuse/nube.tfstate.tflock"
        s3.put_object(
            Bucket=CUBETA,
            Key=candado,
            Body=json.dumps({"ID": "otra-persona", "Operation": "apply", "Who": "alguien más"}),
        )
        self.revisa(
            "con el estado tomado, un segundo apply no entra",
            "Error acquiring the state lock" in self.terraform("nube", "apply", "-auto-approve", espera=1),
        )
        s3.delete_object(Bucket=CUBETA, Key=candado)

        ec2 = self.cliente("ec2")
        tabla = next(
            t
            for t in ec2.describe_route_tables()["RouteTables"]
            if any(e["Key"] == "Name" and e["Value"].startswith("acuse-nodos-") for e in t["Tags"])
        )
        nat = next(r["NatGatewayId"] for r in tabla["Routes"] if "NatGatewayId" in r)
        banco = next(r["DestinationCidrBlock"] for r in tabla["Routes"] if "NatGatewayId" in r)
        ec2.delete_route(RouteTableId=tabla["RouteTableId"], DestinationCidrBlock=banco)
        notado = self.terraform("nube", "plan", "-detailed-exitcode", espera=2)
        self.terraform("nube", "apply", "-auto-approve")
        self.terraform("nube", "plan", "-detailed-exitcode")
        self.revisa(
            "si alguien corta a mano el camino a un banco, se nota y se repone", "aws_route.a_un_banco" in notado
        )

        nombre = {
            t["RouteTableId"]: next((e["Value"] for e in t["Tags"] if e["Key"] == "Name"), "sin nombre")
            for t in ec2.describe_route_tables(Filters=[{"Name": "vpc-id", "Values": [tabla["VpcId"]]}])["RouteTables"]
        }
        rutas = [
            (nombre[t["RouteTableId"]], r)
            for t in ec2.describe_route_tables(RouteTableIds=list(nombre))["RouteTables"]
            for r in t["Routes"]
        ]
        salidas = {r["DestinationCidrBlock"] for _, r in rutas if r.get("NatGatewayId")}
        esperadas = {"203.0.113.10/32", "198.51.100.0/28", "203.0.113.77/32"}
        self.revisa("los nodos sólo salen a los bancos", bool(nat) and salidas == esperadas, ", ".join(sorted(salidas)))
        self.revisa(
            "sólo la red pública, donde no vive nadie, sale a cualquier parte",
            {n for n, r in rutas if r.get("DestinationCidrBlock") == "0.0.0.0/0"} == {"acuse-publica"},
        )
        self.revisa(
            "la base no tiene por dónde salir",
            [r.get("GatewayId") for n, r in rutas if n == "acuse-base-sin-salida"] == ["local"],
        )

        self.terraform("nube", "destroy", "-auto-approve")
        quedan = json.loads(s3.get_object(Bucket=CUBETA, Key="acuse/nube.tfstate")["Body"].read())["resources"]
        bases = self.cliente("rds").describe_db_instances()["DBInstances"]
        redes = [v for v in ec2.describe_vpcs()["Vpcs"] if not v.get("IsDefault")]
        self.revisa(
            "destruir no deja nada",
            not quedan and not bases and not redes and not self.cliente("eks").list_clusters()["clusters"],
        )


def main() -> int:
    servidor = subprocess.Popen(
        [sys.executable, "-m", "moto.server", "-H", "127.0.0.1", "-p", str(PUERTO)],
        env={**os.environ, "S3_IGNORE_SUBDOMAIN_BUCKETNAME": "true", "MOTO_IAM_LOAD_MANAGED_POLICIES": "true"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                socket.create_connection(("127.0.0.1", PUERTO), timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)
        else:
            sys.exit("El emulador no arrancó")
        with tempfile.TemporaryDirectory(prefix="acuse-aws-") as carpeta:
            ensayo = Ensayo(Path(carpeta))
            ensayo.correr()
    finally:
        servidor.terminate()
        servidor.wait(timeout=20)
    print(f"\n{'Falló: ' + '; '.join(ensayo.fallas) if ensayo.fallas else 'El ensayo pasó completo.'}")
    return 1 if ensayo.fallas else 0


if __name__ == "__main__":
    sys.exit(main())
