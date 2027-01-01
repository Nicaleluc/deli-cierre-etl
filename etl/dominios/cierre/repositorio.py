"""Acceso a la base para los enlaces del cierre. SQL siempre parametrizado."""
from __future__ import annotations

FUENTE = "cierre"


def tablas_conocidas(cur) -> dict[str, str]:
    """Nombre en minúscula sin esquema -> clave del nodo `tabla`."""
    cur.execute("SELECT Clave, Nombre FROM grafo.Nodo WHERE Tipo = ?", "tabla")
    salida: dict[str, str] = {}
    for clave, nombre in cur.fetchall():
        corto = (nombre or "").split(".")[-1].lower()
        if corto:
            salida.setdefault(corto, str(clave))
    return salida


def articulos_existentes(cur) -> set[int]:
    cur.execute("SELECT Clave FROM grafo.Nodo WHERE Tipo = ?", "conocimiento")
    return {int(c) for (c,) in cur.fetchall() if str(c).isdigit()}


def asegurar_nodo_ticket(cur, ticket: int) -> bool:
    """Crea el nodo del ticket si falta y el ticket existe en freshdesk.Ticket."""
    cur.execute("""
        INSERT INTO grafo.Nodo (Tipo, Clave, Nombre)
        SELECT 'ticket', CAST(t.Id AS VARCHAR(200)), LEFT(COALESCE(t.Asunto, ''), 300)
        FROM freshdesk.Ticket t
        WHERE t.Id = ?
          AND NOT EXISTS (SELECT 1 FROM grafo.Nodo n
                          WHERE n.Tipo = 'ticket' AND n.Clave = CAST(t.Id AS VARCHAR(200)))
    """, ticket)
    # CAST: pyodbc manda NVARCHAR y sin esto no hay seek sobre las columnas VARCHAR.
    cur.execute("SELECT 1 FROM grafo.Nodo WHERE Tipo = CAST(? AS VARCHAR(40))"
                " AND Clave = CAST(? AS VARCHAR(200))",
                "ticket", str(ticket))
    return cur.fetchone() is not None


def guardar_relacion(cur, tipo: str, origen: int, destino_tipo: str,
                     destino: str, confianza: float, evidencia: str) -> bool:
    """Inserta en mundo.Relacion si no existe. True si insertó."""
    cur.execute("""
        SELECT 1 FROM mundo.Relacion
        WHERE Tipo = ? AND OrigenTipo = 'ticket' AND OrigenId = ?
          AND DestinoTipo = ? AND DestinoId = ? AND Fuente = ?
    """, tipo, str(origen), destino_tipo, destino, FUENTE)
    if cur.fetchone():
        return False
    cur.execute("""
        INSERT INTO mundo.Relacion
            (Tipo, OrigenTipo, OrigenId, DestinoTipo, DestinoId, Fuente,
             Confianza, VersionMinimaId, VersionMaximaId, Evidencia, FechaAlta)
        VALUES (?, 'ticket', ?, ?, ?, ?, ?, NULL, NULL, ?, SYSUTCDATETIME())
    """, tipo, str(origen), destino_tipo, destino, FUENTE,
         round(confianza, 2), evidencia[:400])
    return True


def proyectar_ticket(cur, ticket: int) -> None:
    """Pasa a grafo.Arista las relaciones del ticket que aún no están."""
    cur.execute("""
        INSERT INTO grafo.Arista
            (Tipo, Fuente, Confianza, Evidencia, VersionMinimaId, VersionMaximaId,
             RelacionId, $from_id, $to_id)
        SELECT r.Tipo, r.Fuente, r.Confianza, r.Evidencia,
               r.VersionMinimaId, r.VersionMaximaId, r.Id,
               o.$node_id, d.$node_id
        FROM mundo.Relacion r
        JOIN grafo.Nodo o ON o.Tipo = r.OrigenTipo AND o.Clave = r.OrigenId
        JOIN grafo.Nodo d ON d.Tipo = r.DestinoTipo AND d.Clave = r.DestinoId
        WHERE r.OrigenTipo = 'ticket' AND r.OrigenId = ?
          AND r.Fuente = ?
          AND r.Tipo IN ('ticket_conocimiento','ticket_objeto','ticket_ticket')
          AND NOT EXISTS (SELECT 1 FROM grafo.Arista a WHERE a.RelacionId = r.Id)
    """, str(ticket), FUENTE)
