"""Datos propios de la instalación, leídos de `config/marca.local.json`.

Ese archivo no se versiona: copiar `marca.example.json` y completarlo.
`DELI_MARCA` permite apuntar a otra ruta.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_RUTA = Path(os.getenv("DELI_MARCA") or Path(__file__).resolve().parent / "marca.local.json")
_DATOS = json.loads(_RUTA.read_text(encoding="utf-8-sig")) if _RUTA.exists() else {}

SISTEMA_NOMBRE = _DATOS.get("sistema") or "el sistema de gestión"
PRODUCTOS = tuple(_DATOS.get("productos") or ())
FIRMA = _DATOS.get("firma") or "Saludos."
FOUNDRY_ENDPOINT = _DATOS.get("foundry_endpoint") or ""
PALABRAS_IGNORADAS = tuple(_DATOS.get("palabras_ignoradas") or ())
EXTERNOS = tuple(_DATOS.get("externos") or ())
