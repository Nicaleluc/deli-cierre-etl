"""Vincula cada ticket con los que el analisis anoto como fusionados (`fusionado_con`).

La arista `ticket_ticket` dice que dos tickets se fusionaron, no cual es el
principal. No se crea si el otro ticket no existe o si el par ya esta, en
cualquiera de los dos sentidos.
"""
from __future__ import annotations


def pares_fusion(datos: list[dict]) -> set[tuple[int, int]]:
    """Pares (ticket analizado, otro ticket), uno solo por cada par."""
    pares: set[tuple[int, int]] = set()
    for dato in datos:
        otros = dato.get("fusionado_con")
        if not otros:
            continue
        for otro in otros if isinstance(otros, list) else [otros]:
            texto = str(otro).strip().lstrip("#")
            if not texto.isdigit():
                continue
            a, b = int(dato["ticket"]), int(texto)
            if a != b and (b, a) not in pares:
                pares.add((a, b))
    return pares


def vincular_fusiones(cur, datos: list[dict]) -> int:
    """Crea en un solo paso las aristas que falten y devuelve cuantas."""
    pares = pares_fusion(datos)
    if not pares:
        return 0
    cur.execute("IF OBJECT_ID('tempdb..#fusion') IS NOT NULL DROP TABLE #fusion")
    cur.execute("CREATE TABLE #fusion (A NVARCHAR(50) COLLATE DATABASE_DEFAULT, "
                "B NVARCHAR(50) COLLATE DATABASE_DEFAULT)")
    cur.fast_executemany = True
    cur.executemany("INSERT INTO #fusion (A, B) VALUES (?, ?)",
                    [(str(a), str(b)) for a, b in sorted(pares)])
    cur.execute("""
        INSERT INTO mundo.Relacion
            (Tipo, OrigenTipo, OrigenId, DestinoTipo, DestinoId, Fuente,
             Confianza, Evidencia, FechaAlta)
        OUTPUT INSERTED.Id
        SELECT 'ticket_ticket', 'ticket', f.A, 'ticket', f.B, 'cierre', 0.95,
               'nota de fusion', SYSUTCDATETIME()
        FROM #fusion f
        JOIN freshdesk.Ticket t ON t.Id = TRY_CAST(f.B AS BIGINT)
        WHERE NOT EXISTS (SELECT 1 FROM mundo.Relacion r
                          WHERE r.Tipo = 'ticket_ticket' AND r.OrigenId = f.A AND r.DestinoId = f.B)
          AND NOT EXISTS (SELECT 1 FROM mundo.Relacion r
                          WHERE r.Tipo = 'ticket_ticket' AND r.OrigenId = f.B AND r.DestinoId = f.A)
    """)
    return len(cur.fetchall())
