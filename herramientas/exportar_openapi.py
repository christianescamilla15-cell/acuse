#!/usr/bin/env python3
"""Exporta los contratos OpenAPI a docs/api/: el de la demo (openapi.json) y el del servicio (servicio.json).

    python3 herramientas/exportar_openapi.py            # los reescribe
    python3 herramientas/exportar_openapi.py --revisar  # sale con 1 si lo versionado no está al día

El contrato sale de la propia app (FastAPI): no se escribe a mano. La prueba tests/test_contrato_openapi.py exige que
lo versionado coincida con lo que la app publica, así que un cambio de API sin actualizar el contrato no pasa el CI.
Importar las apps no abre ninguna base ni siembra nada (eso ocurre al arrancar).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESTINO = RAIZ / "docs" / "api"


def contratos() -> dict[Path, str]:
    sys.path.insert(0, str(RAIZ))
    from sqlalchemy.orm import sessionmaker

    from acuse.api.app import app as demo
    from acuse.servicio.ajustes import Ajustes, Rutas
    from acuse.servicio.api import crear_app

    servicio = crear_app(sessionmaker(), Ajustes(bd="", rutas=Rutas([], [])))
    # Sin ordenar llaves: «openapi» e «info» quedan al principio, como las buscan las herramientas que
    # reconocen un contrato por sus primeros bytes (con sort_keys quedaban detrás de «components»).
    return {
        DESTINO / nombre: json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
        for nombre, app in (("openapi.json", demo), ("servicio.json", servicio))
    }


def main() -> int:
    revisar, bien = "--revisar" in sys.argv[1:], True
    for ruta, actual in contratos().items():
        if revisar:
            al_dia = ruta.is_file() and ruta.read_text(encoding="utf-8") == actual
            bien = bien and al_dia
            print(f"{ruta.relative_to(RAIZ)}: {'al día' if al_dia else 'DESACTUALIZADO (corre sin --revisar)'}")
        else:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(actual, encoding="utf-8")
            print(f"{ruta.relative_to(RAIZ)}: {len(json.loads(actual)['paths'])} rutas exportadas")
    return 0 if bien else 1


if __name__ == "__main__":
    raise SystemExit(main())
