"""Reglas puras para sacar enlaces del grafo desde un ticket de cierre.

Sin base ni red. Tres fuentes, todas deterministas:

- fusiones: notas privadas "se fusionará con el ticket N" / "Los tickets con
  los ID N y M se fusionarán con este ticket".
- objetos: tablas citadas en el SQL del técnico (FROM/JOIN/UPDATE/INTO/DELETE),
  contra las tablas que ya existen como nodos del grafo.
- conocimiento: ids de artículos ya existentes que trae el análisis.
"""
from __future__ import annotations

import re

_RE_FUSION_ESTE = re.compile(
    r"se\s+cerrar[aá]\s+y\s+se\s+fusionar[aá]\s+con\s+el\s+ticket\s+(\d{4,9})", re.I)
_RE_FUSION_ID = re.compile(
    r"tickets?\s+con\s+los?\s+ID\s+([\d\s,y]+?)\s+se\s+fusionar[aá]n?\s+con\s+este\s+ticket",
    re.I)
_RE_COMBINADO = re.compile(r"combinado\s+con\s+el\s+ticket\s+(\d{4,9})", re.I)
_RE_NUMERO = re.compile(r"\d{4,9}")
_RE_TABLA = re.compile(
    r"\b(?:from|join|update|into|delete)\s+(?:from\s+)?(?:dbo\.)?\[?([A-Za-z_][\w]*)\]?",
    re.I)


def fusiones(ticket: int, textos: list[str]) -> list[tuple[int, int]]:
    """Pares (origen, destino) de ticket_ticket: el fusionado apunta al que queda."""
    pares: set[tuple[int, int]] = set()
    for texto in textos or []:
        for m in _RE_FUSION_ESTE.finditer(texto):
            pares.add((ticket, int(m.group(1))))
        for m in _RE_FUSION_ID.finditer(texto):
            for n in _RE_NUMERO.findall(m.group(1)):
                pares.add((int(n), ticket))
        for m in _RE_COMBINADO.finditer(texto):
            pares.add((int(m.group(1)), ticket))
    return sorted(p for p in pares if p[0] != p[1])


def objetos_desde_sql(textos: list[str], conocidas: dict[str, str]) -> list[str]:
    """Claves de tablas conocidas citadas en SQL.

    `conocidas` mapea nombre en minúscula sin esquema (`valoresdemo`) a la
    clave del nodo. Solo devuelve lo que existe: nada se inventa.
    """
    vistos: dict[str, None] = {}
    for texto in textos or []:
        for m in _RE_TABLA.finditer(texto):
            clave = conocidas.get(m.group(1).lower())
            if clave is not None:
                vistos[clave] = None
    return list(vistos)


def ids_conocimiento(valor: object, existentes: set[int]) -> list[int]:
    """Ids de artículo del análisis que existen; descarta el resto."""
    if not isinstance(valor, list):
        return []
    return [i for i in dict.fromkeys(valor)
            if isinstance(i, int) and not isinstance(i, bool) and i in existentes]
