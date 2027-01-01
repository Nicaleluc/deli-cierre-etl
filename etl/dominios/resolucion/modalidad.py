"""Persistencia de la modalidad de resolución en `resolucion.ClasificacionTicket`.

La clasificación es una faceta del ticket (D5), no una precondición. La
procedencia se guarda en `ModalidadFuente` (`cierre`, `regla`, `manual`) y
`ModalidadConfianza`; `NULL` = desconocido.
"""
from __future__ import annotations

from etl.analisis.modalidad import MODALIDADES, normalizar


def modalidad_id(cur, codigo: str | None) -> int | None:
    """Id del catálogo para un código de modalidad, o None."""
    clave = normalizar(codigo)
    if clave not in MODALIDADES:
        return None
    cur.execute(
        "SELECT Id FROM catalogo.ModalidadResolucion WHERE Codigo = ?",
        clave,
    )
    fila = cur.fetchone()
    return int(fila[0]) if fila else None


def guardar_modalidad(cur, ticket: int, codigo, *, fuente: str,
                      confianza: float | None = None) -> str | None:
    """Upsert de la modalidad del ticket; devuelve el código guardado o None."""
    clave = normalizar(codigo)
    mod_id = modalidad_id(cur, clave)
    if mod_id is None:
        return None

    conf = None
    if isinstance(confianza, (int, float)) and not isinstance(confianza, bool):
        conf = round(max(0.0, min(1.0, float(confianza))), 4)

    cur.execute(
        """
        MERGE resolucion.ClasificacionTicket WITH (HOLDLOCK) AS t
        USING (SELECT ? AS TicketId) AS s
        ON t.TicketId = s.TicketId
        WHEN MATCHED THEN UPDATE SET
            ModalidadResolucionId = ?,
            ModalidadFuente = ?,
            ModalidadConfianza = ?,
            ActualizadoEn = SYSUTCDATETIME()
        WHEN NOT MATCHED THEN INSERT
            (TicketId, ModalidadResolucionId, ModalidadFuente, ModalidadConfianza,
             Fuente, CreadoEn)
            VALUES (s.TicketId, ?, ?, ?, ?, SYSUTCDATETIME());
        """,
        int(ticket), mod_id, fuente, conf,
        mod_id, fuente, conf, fuente,
    )
    return clave
