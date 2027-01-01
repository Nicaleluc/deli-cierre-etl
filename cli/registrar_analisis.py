"""Registra en resolucion.AnalisisTicket los tickets ya analizados.

Lee los `diagnosticos_*.jsonl` (o el que se indique) y deja una fila por
ticket con modelo, autor, confianza, resuelto y si ya se cargó.
No guarda archivo ni ronda: eso queda en los JSONL y en `_meta.json`.
Idempotente: si el ticket ya está, actualiza.

Uso:
    py -u -m cli.registrar_analisis
    py -u -m cli.registrar_analisis --modelo "claude (Claude Code)" --aplicar
    py -u -m cli.registrar_analisis --archivo temp\\Cloude\\diagnosticos_10.jsonl --aplicar
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from etl.analisis import cierre
from etl.conn.db import get_connection

DIR = cierre.carpeta_cloude(None)

SQL_MERGE = """
MERGE resolucion.AnalisisTicket AS t
USING (SELECT ? AS TicketId) AS s
ON t.TicketId = s.TicketId
WHEN MATCHED THEN UPDATE SET
    Modelo = ?, Autor = ?, Confianza = ?, EsResuelto = ?, AnalizadoEn = ?,
    CargadoEn = COALESCE(t.CargadoEn, ?)
WHEN NOT MATCHED THEN INSERT
    (TicketId, Modelo, Autor, Confianza, EsResuelto, AnalizadoEn, CargadoEn)
    VALUES (?, ?, ?, ?, ?, ?, ?);
"""


def _cargados(cur, ids: list[int]) -> dict[int, datetime]:
    if not ids:
        return {}
    marcas = ", ".join(["?"] * len(ids))
    cur.execute(
        "SELECT d.TicketId, MAX(de.CreadoEn) FROM resolucion.Diagnostico d "
        "JOIN resolucion.Decision de ON de.DiagnosticoId = d.Id "
        f"WHERE d.TicketId IN ({marcas}) GROUP BY d.TicketId", ids)
    return {int(t): fecha for t, fecha in cur.fetchall()}


def _entero(valor) -> int | None:
    limpio = (valor or "").strip().lower() if isinstance(valor, str) else valor
    return {"si": 1, "no": 0}.get(limpio) if limpio in ("si", "no") else None


def main() -> None:
    ap = argparse.ArgumentParser(description="Registra tickets analizados")
    ap.add_argument("--archivo", help="JSONL puntual (default: todos los diagnosticos*.jsonl)")
    ap.add_argument("--modelo", default="claude (Claude Code)",
                    help="modelo que hizo el analisis")
    ap.add_argument("--autor", default="claude:chat", help="autor de la carga")
    ap.add_argument("--aplicar", action="store_true", help="escribe (default: dry-run)")
    ap.add_argument("--dir", help="carpeta base del circuito (default: temp\\Cloude o DELI_CLOUDE_DIR)")
    args = ap.parse_args()

    dir_base = cierre.carpeta_cloude(args.dir)
    archivos = ([Path(args.archivo)] if args.archivo
                else sorted(dir_base.glob("diagnosticos*.jsonl")))
    if not archivos:
        raise SystemExit(f"no hay diagnosticos*.jsonl en {dir_base}")

    total = con_carga = sin_carga = 0
    with get_connection() as con:
        cur = con.cursor()
        for ruta in archivos:
            filas = []
            for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
                try:
                    o = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if isinstance(o.get("ticket"), int):
                    filas.append(o)
            ids = [int(o["ticket"]) for o in filas]
            cargados = _cargados(cur, ids)
            analizado = datetime.fromtimestamp(
                ruta.stat().st_mtime, timezone.utc).replace(tzinfo=None)

            con_carga_archivo = 0
            for i, o in enumerate(filas, 1):
                ticket = int(o["ticket"])
                confianza = o.get("confianza")
                confianza = round(float(confianza), 2) if isinstance(confianza, (int, float)) else None
                resuelto = _entero(o.get("resuelto"))
                cargado = cargados.get(ticket)
                if cargado is not None:
                    con_carga_archivo += 1
                if not args.aplicar:
                    continue
                cur.execute(SQL_MERGE,
                            ticket, args.modelo, args.autor, confianza, resuelto,
                            analizado, cargado,
                            ticket, args.modelo, args.autor, confianza, resuelto,
                            analizado, cargado)
                if i % 200 == 0:
                    con.commit()
            if args.aplicar:
                con.commit()

            total += len(filas)
            con_carga += con_carga_archivo
            sin_carga += len(filas) - con_carga_archivo
            print(f"{ruta.name}: {len(filas)} filas | con carga {con_carga_archivo} | "
                  f"sin carga {len(filas) - con_carga_archivo}")

    print(f"TOTAL: {total} | con carga {con_carga} | sin carga {sin_carga}")
    if not args.aplicar:
        print("Dry-run: no se escribio nada. Usa --aplicar.")


if __name__ == "__main__":
    main()
