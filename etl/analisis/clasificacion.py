"""Listas y validación de producto, motivo, categoría, subcategoría y prioridad.

Las categorías salen de `config/catalogo` y los motivos están acá.
Solo depende de `config`; `scripts/tandas.py` la carga sin el resto del paquete.
"""
from __future__ import annotations

from config import marca
from config.catalogo import CATEGORIA_EN_BASE, CATEGORIAS

PRODUCTOS = marca.PRODUCTOS
PRIORIDADES = ("Baja", "Media", "Alta", "Urgente")

# Nombres de `catalogo.Motivo`.
MOTIVOS = {
 "Problemas":"algo falla o da error",
 "Consultas / Reportes":"pregunta como hacer algo o pide un informe",
 "Configuración / Instalación":"configurar, instalar, habilitar o dar de alta",
 "Modificaciones":"cambiar o corregir un dato ya cargado",
 "Anulaciones / Eliminaciones":"anular o borrar algo ya cargado",
 "Actualizaciones":"actualizar version del sistema, maestros o listas",
 "Llamada":"solo registra una llamada telefonica",
 "Alarmas":"aviso automatico de un monitor",
}


CAMPOS = ("producto", "motivo", "categoria", "subcategoria", "prioridad")


def _elegir(valor, opciones) -> str | None:
    if not isinstance(valor, str):
        return None
    clave = valor.strip().lower()
    return next((o for o in opciones if o.lower() == clave), None)


def normalizar(dato: dict) -> dict:
    """Los cinco campos con el nombre exacto, o None. La categoría sale de la subcategoría."""
    sub, categoria = None, _elegir(dato.get("categoria"), CATEGORIAS)
    for cat, subs in CATEGORIAS.items():
        encontrada = _elegir(dato.get("subcategoria"), subs)
        if encontrada:
            sub, categoria = encontrada, cat
    return {
        "producto": _elegir(dato.get("producto"), PRODUCTOS),
        "motivo": _elegir(dato.get("motivo"), MOTIVOS),
        "categoria": categoria,
        "subcategoria": sub,
        "prioridad": _elegir(dato.get("prioridad"), PRIORIDADES),
    }


def lista_compacta() -> str:
    """Valores permitidos, sin descripciones (para el modelo local)."""
    return "\n".join([
        f"- producto: {', '.join(PRODUCTOS) or 'null'}.",
        f"- motivo: {', '.join(MOTIVOS)}.",
        f"- prioridad: {', '.join(PRIORIDADES)}.",
        "- categoria y subcategoria:",
        *(f"  - {c}: {', '.join(subs)}." for c, subs in CATEGORIAS.items()),
    ])
