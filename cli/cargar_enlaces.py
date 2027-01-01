"""Carga los enlaces nuevos de un ticket de cierre al grafo.

Para cada ticket de `diagnosticos_<ronda>.jsonl`:
  - ticket_ticket: fusiones, desde las notas de `entrada/r<ronda>/` y el campo
    `fusionado_con`.
  - ticket_objeto: tablas que el técnico citó en SQL (solo tablas ya existentes
    en el grafo).
  - ticket_conocimiento: ids del campo `conocimiento` (solo artículos que ya
    existen; no se crea ninguno).

Idempotente. Por defecto es dry-run: cuenta lo que escribiría.

Uso:
    py -u -m cli.cargar_enlaces --ronda 70
    py -u -m cli.cargar_enlaces --ronda 70 --aplicar
    py -u -m cli.cargar_enlaces --archivo temp\\Cloude\\diagnosticos_70.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from config.settings import CIERRE_DIR
from etl.conn.db import get_connection
from etl.dominios.cierre import enlaces, repositorio


def _jsonl(ruta: Path) -> list[dict]:
    filas = []
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        if linea.strip().startswith("{"):
            try:
                filas.append(json.loads(linea))
            except json.JSONDecodeError:
                continue
    return filas


def _textos_entrada(base: Path, ronda: int | None) -> dict[int, list[str]]:
    """Notas del técnico por ticket, desde entrada/r<ronda>/parte_*.jsonl."""
    salida: dict[int, list[str]] = {}
    if ronda is None:
        return salida
    for ruta in sorted((base / "entrada" / f"r{ronda}").glob("parte_*.jsonl")):
        for fila in _jsonl(ruta):
            if isinstance(fila.get("ticket"), int):
                salida[fila["ticket"]] = [
                    n.get("texto") or "" for n in fila.get("tecnico") or []]
    return salida


def _ronda(ruta: Path) -> int | None:
    sufijo = ruta.stem.removeprefix("diagnosticos_")
    if ruta.stem == "diagnosticos":
        return 1
    return int(sufijo) if sufijo.isdigit() else None


def main() -> None:
    ap = argparse.ArgumentParser(description="Carga enlaces nuevos del cierre")
    ap.add_argument("--ronda", type=int, help="número de ronda (usa CIERRE_DIR)")
    ap.add_argument("--archivo", help="ruta del diagnosticos_<ronda>.jsonl")
    ap.add_argument("--aplicar", action="store_true", help="escribe (default: dry-run)")
    ap.add_argument("--limite", type=int, default=0,
                    help="solo los primeros N tickets con enlaces (prueba)")
    args = ap.parse_args()

    if args.archivo:
        ruta = Path(args.archivo)
    elif args.ronda:
        nombre = "diagnosticos.jsonl" if args.ronda == 1 else f"diagnosticos_{args.ronda}.jsonl"
        ruta = CIERRE_DIR / nombre
        if not ruta.exists():
            ruta = CIERRE_DIR / "cargados" / nombre
    else:
        raise SystemExit("pasar --ronda o --archivo")
    if not ruta.exists():
        raise SystemExit(f"no existe {ruta}")

    base = ruta.resolve().parent
    if base.name.lower() == "cargados":
        base = base.parent
    filas = _jsonl(ruta)
    textos = _textos_entrada(base, _ronda(ruta))
    print(f"tickets: {len(filas)} | con notas de entrada: {len(textos)}"
          f" | {'APLICAR' if args.aplicar else 'dry-run'}")

    con = get_connection()
    cur = con.cursor()
    tablas = repositorio.tablas_conocidas(cur)
    articulos = repositorio.articulos_existentes(cur)
    conteo = {"ticket_ticket": 0, "ticket_objeto": 0, "ticket_conocimiento": 0,
              "ya_existian": 0, "sin_nodo": 0}
    con_enlaces = 0
    try:
        for fila in filas:
            if args.limite and con_enlaces >= args.limite:
                break
            ticket = fila.get("ticket")
            if not isinstance(ticket, int):
                continue
            notas = textos.get(ticket, [])
            pares = set(enlaces.fusiones(ticket, notas))
            for n in fila.get("fusionado_con") or []:
                if isinstance(n, int) and n != ticket:
                    pares.add((n, ticket))
            objetos = enlaces.objetos_desde_sql(notas, tablas)
            saberes = enlaces.ids_conocimiento(fila.get("conocimiento"), articulos)

            pendientes = (
                [("ticket_ticket", "ticket", str(d), 0.95, "nota de fusion", o)
                 for o, d in sorted(pares)]
                + [("ticket_objeto", "tabla", c, 0.8, "tabla citada en SQL del tecnico", ticket)
                   for c in objetos]
                + [("ticket_conocimiento", "conocimiento", str(i), 0.7,
                    "articulo indicado en el analisis", ticket) for i in saberes]
            )
            if pendientes:
                con_enlaces += 1
            for tipo, destino_tipo, destino, conf, evidencia, origen in pendientes:
                if not args.aplicar:
                    conteo[tipo] += 1
                    continue
                if not repositorio.asegurar_nodo_ticket(cur, origen) or (
                        destino_tipo == "ticket"
                        and not repositorio.asegurar_nodo_ticket(cur, int(destino))):
                    conteo["sin_nodo"] += 1
                    continue
                if repositorio.guardar_relacion(
                        cur, tipo, origen, destino_tipo, destino, conf, evidencia):
                    conteo[tipo] += 1
                else:
                    conteo["ya_existian"] += 1
            if args.aplicar and pendientes:
                for origen in {p[5] for p in pendientes}:
                    repositorio.proyectar_ticket(cur, origen)
                con.commit()
    finally:
        print("resumen:", conteo)
        if not args.aplicar:
            print("Dry-run: no se escribio nada. Usa --aplicar.")
        con.close()


if __name__ == "__main__":
    main()
