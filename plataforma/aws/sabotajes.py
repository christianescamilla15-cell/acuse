"""Quita una defensa a la vez y exige que `terraform test` lo note. Una prueba que no falla nunca no vigila nada.

    python plataforma/aws/sabotajes.py
"""
# ruff: noqa: E501 — es una tabla: un sabotaje por línea se lee mejor que partido
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NUBE = Path(__file__).resolve().parent / "nube"
SABOTAJES = [
    ("los nodos salen a cualquier parte", "red.tf", "destination_cidr_block = each.value.destino", 'destination_cidr_block = "0.0.0.0/0"'),
    ("una salida ancha se acepta", "variables.tf", ">= 24, false)", ">= 0, false)"),
    ("las puertas de AWS aceptan otras cuentas", "red.tf", '"aws:PrincipalAccount" = local.cuenta', '"aws:PrincipalAccount" = "*"'),
    ("la base con una sola copia", "base.tf", "multi_az               = true", "multi_az               = false"),
    ("la base sin TLS obligatorio", "base.tf", 'name  = "rds.force_ssl"\n    value = "1"', 'name  = "rds.force_ssl"\n    value = "0"'),
    ("la base se puede borrar", "base.tf", "deletion_protection       = !var.desechable", "deletion_protection       = false"),
    ("los respaldos se pueden borrar", "respaldos.tf", "min_retention_days = 30", "min_retention_days = 1"),
    ("el despachador lee las llaves de los bancos", "identidades.tf", "despachador = [aws_secretsmanager_secret.conexion.arn]",
     "despachador = concat([aws_secretsmanager_secret.conexion.arn], local.llaves_acuses)"),
    ("un proceso usa la identidad de otro", "identidades.tf", '"aws:RequestTag/kubernetes-service-account" = "acuse-${each.key}"',
     '"aws:RequestTag/kubernetes-service-account" = "acuse-api"'),
    ("publica cualquier rama", "identidades.tf", ":ref:refs/heads/main", ":*"),
    ("el clúster se ve desde internet", "cluster.tf", "endpoint_public_access  = false", "endpoint_public_access  = true"),
    ("un pod toma las credenciales del nodo", "cluster.tf", "http_put_response_hop_limit = 1", "http_put_response_hop_limit = 2"),
    ("las reglas de red no cierran nada", "cluster.tf", 'enableNetworkPolicy = "true"', 'enableNetworkPolicy = "false"'),
    ("una base callada pasa por sana", "avisos.tf", '"breaching"', '"notBreaching"'),
]


def prueba(carpeta: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["terraform", f"-chdir={carpeta}", "test", "-no-color"], capture_output=True, text=True)


def main() -> int:
    vivos = []
    with tempfile.TemporaryDirectory(prefix="acuse-sabotajes-") as tmp:
        base = Path(tmp) / "nube"
        shutil.copytree(NUBE, base, ignore=shutil.ignore_patterns(".terraform", "*.tfstate*"))
        subprocess.run(["terraform", f"-chdir={base}", "init", "-backend=false", "-input=false", "-lockfile=readonly"], check=True, capture_output=True)
        if prueba(base).returncode:
            sys.exit("Las pruebas ya fallaban antes de sabotear nada")
        for que, archivo, sano, roto in SABOTAJES:
            ruta = base / archivo
            original = ruta.read_text()
            if original.count(sano) != 1:
                sys.exit(f"«{que}»: el texto a cambiar aparece {original.count(sano)} veces en {archivo}")
            ruta.write_text(original.replace(sano, roto))
            r = prueba(base)
            ruta.write_text(original)
            # Tiene que fallar una comprobación, no la sintaxis: un sabotaje mal escrito también «falla».
            quien = re.findall(r'run "(\w+)"\.\.\. fail', r.stdout)
            notado = bool(quien) and any(x in r.stdout + r.stderr for x in ("Test assertion failed", "Missing expected failure"))
            print(f"{'notado       ' if notado else 'NADIE LO NOTÓ'}  {que}  ({', '.join(quien)})", flush=True)
            if not notado:
                vivos.append(que)
                print(r.stdout[-1500:], r.stderr[-1500:])
    print(f"\n{len(SABOTAJES) - len(vivos)} de {len(SABOTAJES)} sabotajes notados.")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
