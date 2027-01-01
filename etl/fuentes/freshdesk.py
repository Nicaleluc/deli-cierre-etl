"""Consulta mínima a Freshdesk: si un ticket tiene conversaciones."""
from __future__ import annotations

import os

import requests


def tiene_conversaciones(ticket: int) -> bool | None:
    """True o False según Freshdesk (False si el ticket fue borrado). None si no
    se pudo saber: falta la configuración, no hay cupo o falló la consulta."""
    dominio = os.getenv("DOMAIN", "").strip().rstrip("/")
    clave = os.getenv("API_KEY", "")
    if not dominio or not clave:
        return None
    if not dominio.startswith(("http://", "https://")):
        dominio = "https://" + dominio
    try:
        r = requests.get(f"{dominio}/api/v2/tickets/{int(ticket)}/conversations",
                         auth=(clave, "X"), params={"per_page": 1}, timeout=30)
        if r.status_code == 404:
            return False
        if r.status_code != 200:
            return None
        return bool(r.json())
    except (requests.RequestException, ValueError):
        return None
