"""Lo que la pila de AWS y sus documentos dicen uno del otro. Terraform se prueba aparte, en plataforma/aws/nube."""
from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NUBE = "\n".join(p.read_text(encoding="utf-8") for p in sorted((RAIZ / "plataforma/aws/nube").glob("*.tf")))
RUNBOOK = (RAIZ / "RUNBOOK.md").read_text(encoding="utf-8")


def test_cada_alarma_de_la_base_dice_que_hacer_en_una_seccion_que_existe():
    seccion = re.search(r"RUNBOOK\.md, sección «([^»]+)»", NUBE).group(1)
    texto = RUNBOOK.split(f"## {seccion}\n", 1)[1]
    alarmas = re.findall(r"^    (base-[a-z-]+) = \{", NUBE, re.M)
    assert len(alarmas) == 3
    assert [a for a in alarmas if f"`{a}`" not in texto] == []


def test_lo_que_el_ensayo_deja_fuera_existe_en_la_pila_y_esta_dicho():
    ensayo = (RAIZ / "plataforma/aws/ensayo.py").read_text(encoding="utf-8")
    fuera = re.findall(r'"(aws_\w+)\.(\w+)"', ensayo.split("SIN_EMULADOR = (", 1)[1].split("\n)", 1)[0])
    recursos = re.findall(r'^resource "(\w+)" "(\w+)"', NUBE, re.M)
    assert fuera and set(fuera) <= set(recursos)
    # Si alguien apaga otra pieza para que el ensayo pase, el documento que dice cuántas son deja de ser cierto.
    adr = (RAIZ / "docs/adr/0013-la-nube-en-terraform.md").read_text(encoding="utf-8")
    assert len(fuera) == 11 and "no conoce once piezas" in adr


def test_la_tabla_de_costos_suma_y_el_aviso_queda_arriba():
    adr = (RAIZ / "docs/adr/0013-la-nube-en-terraform.md").read_text(encoding="utf-8")
    tabla = adr.split("| Pieza | Al mes |", 1)[1].split("\n\n", 1)[0]
    cifras = [float(x) for x in re.findall(r"\| \**([\d.]+)\** \|$", tabla, re.M)]
    assert len(cifras) == 7 and abs(sum(cifras[:-1]) - cifras[-1]) < 0.005
    tope = int(re.search(r'variable "tope_mensual_usd".*?default\s+= (\d+)', NUBE, re.S).group(1))
    assert cifras[-1] < tope * 0.9 and f"{tope:,}" in adr
