"""Persistencia de la clasificación de cierre en `resolucion.ClasificacionTicket`."""
from __future__ import annotations

from etl.analisis import clasificacion, gestion

# Columna -> (tabla del catálogo, nombre validado)
_CATALOGOS = {
    "ProductoId": ("Producto", "producto"),
    "MotivoId": ("Motivo", "motivo"),
    "CategoriaId": ("Categoria", "categoria"),
    "SubcategoriaId": ("Subcategoria", "subcategoria"),
    "PrioridadId": ("Prioridad", "prioridad"),
    "TipoResponsableId": ("TipoResponsable", "gestion"),
}


def _relacionar_producto(cur, ticket: int, producto_id: int, fuente: str, confianza) -> None:
    """Arista ticket -> producto. No hace nada hasta aplicar `sql/002_arista_ticket_producto.sql`."""
    if not isinstance(confianza, (int, float)) or isinstance(confianza, bool):
        confianza = 0.0  # la columna no admite NULL
    cur.execute(
        """
        INSERT INTO mundo.Relacion
            (Tipo, OrigenTipo, OrigenId, DestinoTipo, DestinoId, Fuente,
             Confianza, FechaAlta)
        SELECT 'ticket_producto', 'ticket', ?, 'producto', ?, ?, ?, SYSUTCDATETIME()
        WHERE EXISTS (SELECT 1 FROM grafo.AristaTipoValido WHERE Tipo = 'ticket_producto')
          AND NOT EXISTS (SELECT 1 FROM mundo.Relacion
                          WHERE Tipo = 'ticket_producto' AND OrigenTipo = 'ticket'
                            AND OrigenId = ? AND Fuente = ?)
        """,
        str(ticket), str(producto_id), fuente,
        round(float(confianza), 2), str(ticket), fuente,
    )


def guardar_clasificacion(cur, ticket: int, dato: dict, *, fuente: str) -> list[str]:
    """Upsert de lo que venga en la fila; devuelve las columnas guardadas.

    Lo que falta, o no está en el catálogo, no se toca.
    """
    valores = clasificacion.normalizar(dato)
    valores["gestion"] = gestion.normalizar(dato.get("gestion"))
    valores["categoria"] = clasificacion.CATEGORIA_EN_BASE.get(
        valores["categoria"], valores["categoria"])

    ids: dict[str, int] = {}
    for columna, (tabla, campo) in _CATALOGOS.items():
        if valores[campo] is None:
            continue
        cur.execute(f"SELECT MIN(Id) FROM catalogo.{tabla} WHERE Nombre = ?", valores[campo])
        fila = cur.fetchone()
        if fila and fila[0] is not None:
            ids[columna] = int(fila[0])
    if not ids:
        return []

    columnas = list(ids)
    cur.execute(
        f"""
        MERGE resolucion.ClasificacionTicket WITH (HOLDLOCK) AS t
        USING (SELECT ? AS TicketId) AS s
        ON t.TicketId = s.TicketId
        WHEN MATCHED THEN UPDATE SET
            {", ".join(f"{c} = ?" for c in columnas)},
            Fuente = ?,
            ActualizadoEn = SYSUTCDATETIME()
        WHEN NOT MATCHED THEN INSERT
            (TicketId, {", ".join(columnas)}, Fuente, CreadoEn)
            VALUES (s.TicketId, {", ".join("?" for _ in columnas)}, ?, SYSUTCDATETIME());
        """,
        int(ticket), *ids.values(), fuente, *ids.values(), fuente,
    )
    if "ProductoId" in ids:
        _relacionar_producto(cur, int(ticket), ids["ProductoId"], fuente, dato.get("confianza"))
    return columnas
