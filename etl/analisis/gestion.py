"""Tipo de gestión de un ticket (catálogo `catalogo.TipoResponsable`)."""
from __future__ import annotations

GESTIONES = ("Usuario", "Técnico", "Sistema", "Externo", "Infraestructura")
_POR_CLAVE = {g.lower().replace("é", "e"): g for g in GESTIONES}


def normalizar(valor) -> str | None:
    """Nombre tal como está en el catálogo, o None."""
    if not isinstance(valor, str):
        return None
    return _POR_CLAVE.get(valor.strip().lower().replace("é", "e"))
