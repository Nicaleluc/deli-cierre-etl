"""Categorías del negocio: `config/catalogo.local.json` o, si no está, la plantilla.

El archivo local no se versiona: copiar `catalogo.template.json` y completarlo con
los nombres de la base. `DELI_CATALOGO` permite apuntar a otra ruta.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_DIR = Path(__file__).resolve().parent
_LOCAL = _DIR / "catalogo.local.json"
_RUTA = Path(os.getenv("DELI_CATALOGO")
             or (_LOCAL if _LOCAL.exists() else _DIR / "catalogo.template.json"))
_DATOS = json.loads(_RUTA.read_text(encoding="utf-8-sig"))

CATEGORIAS = _DATOS["categorias"]
# Nombre de la lista -> nombre que ya existe en `catalogo.Categoria`.
CATEGORIA_EN_BASE = _DATOS.get("categoria_en_base") or {}
