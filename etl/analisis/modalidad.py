"""Modalidad de resolución de un ticket (faceta de clasificación).

No es una acción del mundo ni el responsable: describe cómo se cierra el
ticket. Tres valores cerrados y `None` = desconocido (D7):

- `respuesta`:    se resuelve solo respondiendo (ruta a un listado, pantalla
                  o instructivo), sin cambiar datos.
- `base_datos`:   se resuelve ejecutando una acción que modifica datos en la
                  base (INSERT/UPDATE/DELETE/EXEC o procedimiento).
- `coordinacion`: requiere coordinar con el cliente (capacitación,
                  actualización de versión, integración de terminales, etc.).

El catálogo vive en `catalogo.ModalidadResolucion`; este módulo normaliza y
clasifica texto (para reglas y para validar la salida del modelo).
"""
from __future__ import annotations

import re
import unicodedata

MODALIDADES = ("respuesta", "base_datos", "coordinacion")

_ALIAS = {
    "respuesta": "respuesta",
    "respuesta / orientacion": "respuesta",
    "orientacion": "respuesta",
    "informativa": "respuesta",
    "solo respuesta": "respuesta",
    "base_datos": "base_datos",
    "base de datos": "base_datos",
    "base-datos": "base_datos",
    "db": "base_datos",
    "sql": "base_datos",
    "coordinacion": "coordinacion",
    "coordinacion con el cliente": "coordinacion",
    "coordinar": "coordinacion",
}


def _sin_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )


def normalizar(valor) -> str | None:
    """Normaliza la salida del modelo (código o alias) a una clave válida."""
    if not isinstance(valor, str):
        return None
    limpio = _sin_acentos(valor).strip().lower()
    limpio = re.sub(r"\s+", " ", limpio)
    return _ALIAS.get(limpio)


# Reglas deterministas (texto ya normalizado sin acentos). Son conservadoras:
# un empate o la ausencia de señal devuelve desconocido.
_PATRONES = {
    "coordinacion": [
        r"\bcoordin\w*\b",
        r"\bagend\w*\b",
        r"\bcapacit\w*\b",
        r"\bactualiz\w*\b.{0,30}\b(version|sistema|software|equipo|puesto)\b",
        r"\bintegra(cion|r|do|da|ndo|ron|mos|ba|ban|s|e|o)?\b",
        r"\bterminal(es)?\b.{0,25}\b(tarjeta|pago|posnet|pinpad)\b",
        r"\btarjetas?\b.{0,20}\bterminal(es)?\b",
        r"\bposnet\b|\bpinpad\b",
    ],
    "base_datos": [
        r"\b(insert|update|delete)\b",
        r"\bsql\b",
        r"\bbase de datos\b",
        r"\bprocedimiento almacenado\b",
        r"\bscript\b",
        r"\b(ejecuta|ejecuto|correr|corrio)\b.{0,25}\b(procedimiento|sp|script|consulta)\b",
        r"\b(modifica|modifico|actualiza|actualizo|inserta|inserto|carga|cargo|corrige|corrigio)\b"
        r".{0,25}\b(tabla|registro|dato|base|campo)\b",
        r"\bse (modifico|actualizo|corrigio|inserto|cargo|borro|elimino)\b.{0,20}\b(base|tabla|registro)\b",
        r"\ben (la )?base\b",
    ],
    "respuesta": [
        r"\bruta\b",
        r"\bmenu\b",
        r"\blistado\b",
        r"\binstructivo\b",
        r"\bpaso a paso\b",
        r"\bpantalla\b",
        r"\bopcion\b",
        r"\bse (indica|indico|explica|explico|informa|informo|responde|respondio|"
        r"muestra|mostro|envia|envio)\b",
        r"\bse le (indica|indico|explica|explico|informa|informo|envia|envio)\b",
    ],
}

_COMPILADOS = {
    tipo: [re.compile(p) for p in patrones]
    for tipo, patrones in _PATRONES.items()
}


def clasificar_por_texto(resultado: str | None,
                         accion: str | None) -> tuple[str | None, float]:
    """Deriva modalidad desde `Resultado` + `AccionTexto` por reglas.

    Devuelve `(codigo, confianza)` o `(None, 0.0)` si no hay señal clara.
    """
    texto = _sin_acentos(f"{resultado or ''} {accion or ''}").lower()
    if not texto.strip():
        return None, 0.0

    conteo = {
        tipo: sum(1 for rx in rx_tipo if rx.search(texto))
        for tipo, rx_tipo in _COMPILADOS.items()
    }
    maximo = max(conteo.values())
    if maximo == 0:
        return None, 0.0
    ganadores = [tipo for tipo, n in conteo.items() if n == maximo]
    if len(ganadores) != 1:
        return None, 0.0
    confianza = round(min(0.85, 0.45 + 0.15 * maximo), 2)
    return ganadores[0], confianza
