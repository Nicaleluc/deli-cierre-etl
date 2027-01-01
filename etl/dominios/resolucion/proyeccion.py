"""Proyección inmediata del ticket a `grafo.*`."""
from __future__ import annotations


def proyectar_ticket(cur, ticket: int) -> None:
    """Deja el nodo del ticket y sus aristas en grafo.* en el momento.

    Sin esto, el ticket y sus matches recién aparecen en el grafo en la
    proyección diaria de las 05:15.
    """
    cur.execute("""
        INSERT INTO grafo.Nodo (Tipo, Clave, Nombre)
        SELECT 'ticket', CAST(t.Id AS VARCHAR(200)), LEFT(COALESCE(t.Asunto, ''), 300)
        FROM freshdesk.Ticket t
        WHERE t.Id = ?
          AND NOT EXISTS (SELECT 1 FROM grafo.Nodo n
                          WHERE n.Tipo = 'ticket' AND n.Clave = CAST(t.Id AS VARCHAR(200)))
    """, ticket)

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
          AND r.Fuente <> 'migracion'
          AND NOT EXISTS (SELECT 1 FROM grafo.Arista a WHERE a.RelacionId = r.Id)
    """, str(ticket))
