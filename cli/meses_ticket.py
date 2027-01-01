"""Lista los meses con tickets cerrados y cuántos no tienen diagnóstico previo.

Solo lectura. Útil para decidir el rango de `cli.recolectar_meses`.

Uso:
    py -u -m cli.meses_ticket
"""
from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from etl.conn.db import get_connection

ESTADOS_CERRADOS = (4, 5)


def main() -> None:
    with get_connection() as con:
        cur = con.cursor()
        cur.execute(
            "SELECT MIN(FechaCreacion), MAX(FechaCreacion), COUNT_BIG(*) "
            "FROM freshdesk.Ticket WITH (NOLOCK) WHERE EstadoId IN (?, ?)",
            *ESTADOS_CERRADOS)
        print("rango FechaCreacion cerrados:", cur.fetchall())

        cur.execute(
            "SELECT YEAR(t.FechaCreacion), MONTH(t.FechaCreacion), COUNT_BIG(*) "
            "FROM freshdesk.Ticket t WITH (NOLOCK) "
            "WHERE t.EstadoId IN (?, ?) AND NOT EXISTS "
            "(SELECT 1 FROM resolucion.Diagnostico d WITH (NOLOCK) "
            " WHERE d.TicketId = t.Id) "
            "GROUP BY YEAR(t.FechaCreacion), MONTH(t.FechaCreacion) "
            "ORDER BY 1 DESC, 2 DESC",
            *ESTADOS_CERRADOS)
        filas = [(f"{int(a):04d}-{int(m):02d}", int(n)) for a, m, n in cur.fetchall()]

    print(f"meses con pendientes: {len(filas)} | total: {sum(n for _, n in filas)}")
    for mes, n in filas:
        print(f"  {mes}: {n}")


if __name__ == "__main__":
    main()
