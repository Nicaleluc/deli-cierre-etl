"""Analiza tickets de cierre por código y escribe las partes JSONL.

Dos caminos, mismo recorte y mismos filtros:

    --recolectar  -> SELECT + compactado -> entrada/r<ronda>/parte_NN.jsonl
                     (sin modelo; Claude analiza esos archivos)
    (default)     -> SELECT + compactado -> Ollama -> partes/r<ronda>_parte_NN.jsonl

Solo lectura: no ejecuta DML.

Uso:
    py -u -m cli.analizar_cierre --mes 2026-11 --recolectar --limite 1000
    py -u -m cli.analizar_cierre --mes 2026-11 --limite 400
    py -u -m cli.analizar_cierre --mes 2026-11 --ronda 10 --lote 35
    py -u -m cli.analizar_cierre --mes 2026-11 --dry-run       # 1 lote, sin modelo ni archivos
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from config.settings import OLLAMA_LLM_MODEL
from etl.analisis import cierre
from etl.conn.db import get_connection

DIR = Path(__file__).resolve().parents[1] / "temp" / "Cloude"
PARTES = DIR / "partes"
ENTRADA = DIR / "entrada"
REPO = Path(__file__).resolve().parents[1]


def _configurar_dir(valor: str | None = None) -> None:
    """Fija la carpeta base (--dir / DELI_CLOUDE_DIR / temp\\Cloude)."""
    global DIR, PARTES, ENTRADA
    DIR = cierre.carpeta_cloude(valor)
    PARTES = DIR / "partes"
    ENTRADA = DIR / "entrada"


def _ids_hechos() -> dict[int, str]:
    """Tickets ya analizados, con el archivo donde aparecen."""
    hechos: dict[int, str] = {}
    archivos = (sorted(DIR.glob("diagnosticos*.jsonl")) +
                sorted((DIR / "cargados").glob("diagnosticos*.jsonl")) +
                sorted(PARTES.glob("*.jsonl")))
    for ruta in archivos:
        for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
            linea = linea.strip()
            if not linea.startswith("{"):
                continue
            try:
                ticket = json.loads(linea).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                hechos.setdefault(ticket, ruta.name)
    return hechos


def _ronda_siguiente() -> int:
    """La ronda nueva es la siguiente a la última `diagnosticos[_N].jsonl`."""
    maxima = 0
    for carpeta in (DIR, DIR / "cargados"):
        if (carpeta / "diagnosticos.jsonl").exists():
            maxima = max(maxima, 1)
        for ruta in carpeta.glob("diagnosticos_*.jsonl"):
            sufijo = ruta.stem.split("_")[-1]
            if sufijo.isdigit():
                maxima = max(maxima, int(sufijo))
    for ruta in PARTES.glob("r*_parte_*.jsonl"):
        numero = ruta.name.split("_")[0][1:]
        if numero.isdigit():
            maxima = max(maxima, int(numero))
    return maxima + 1


def _parte_siguiente(ronda: int) -> int:
    """Primer número de parte libre (ignora las correcciones _99)."""
    maximo = 0
    for ruta in PARTES.glob(f"r{ronda}_parte_*.jsonl"):
        sufijo = ruta.stem.split("_")[-1]
        if sufijo.isdigit() and int(sufijo) < 90:
            maximo = max(maximo, int(sufijo))
    for ruta in (ENTRADA / f"r{ronda}").glob("parte_*.jsonl"):
        sufijo = ruta.stem.split("_")[-1]
        if sufijo.isdigit() and int(sufijo) < 90:
            maximo = max(maximo, int(sufijo))
    return maximo + 1


def _ids_recolectados() -> set[int]:
    """Tickets ya volcados a entrada/r*/ (no necesariamente analizados)."""
    salida: set[int] = set()
    for ruta in ENTRADA.glob("r*/parte_*.jsonl"):
        for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
            try:
                ticket = json.loads(linea).get("ticket")
            except (json.JSONDecodeError, AttributeError):
                continue
            if isinstance(ticket, int):
                salida.add(ticket)
    return salida


def _leer_ids(cur, limite: int, desde: int | None, inicio, fin,
              piso: int = 0) -> list[int]:
    sql = cierre.SQL_IDS_DESDE if desde is not None else cierre.SQL_IDS
    cur.execute(sql, cierre.parametros_ids(limite, desde, inicio, fin, piso))
    return [int(fila[0]) for fila in cur.fetchall()]


def _leer_tickets(cur, ids: list[int]) -> dict[int, tuple[str, str]]:
    marcas = cierre.marcadores(len(ids))
    cur.execute(cierre.SQL_TICKETS + marcas + ")", ids)
    return {int(t): (a or "", d or "") for t, a, d in cur.fetchall()}


def _leer_conversaciones(cur, ids: list[int]) -> dict[int, list[dict]]:
    marcas = cierre.marcadores(len(ids))
    cur.execute(cierre.SQL_CONVERSACIONES + marcas + ") ORDER BY TicketId, CreadoEn", ids)
    salida: dict[int, list[dict]] = {}
    for ticket, entrante, privada, cuerpo in cur.fetchall():
        salida.setdefault(int(ticket), []).append({
            "de_cliente": bool(entrante),
            "nota_privada": bool(privada),
            "texto": cuerpo or "",
        })
    return salida


def _escribir_jsonl(ruta: Path, filas: list[dict], modo: str = "a") -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open(modo, encoding="utf-8") as archivo:
        for fila in filas:
            archivo.write(json.dumps(fila, ensure_ascii=False) + "\n")


def _sha(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()[:12] if ruta.exists() else ""


def _git() -> tuple[str, bool]:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, text=True, timeout=5).strip()
        sucio = bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO, text=True, timeout=5).strip())
        return commit, sucio
    except (subprocess.SubprocessError, OSError):
        return "", False


def _resumen_entrada(ronda: int) -> tuple[int, int | None, int | None, int]:
    archivos = sorted((ENTRADA / f"r{ronda}").glob("parte_*.jsonl"))
    tickets = []
    for ruta in archivos:
        for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
            try:
                ticket = json.loads(linea).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                tickets.append(ticket)
    return (len(tickets), min(tickets) if tickets else None,
            max(tickets) if tickets else None, len(archivos))


def escribir_meta(ronda: int, limite: int, lote: int,
                  mes: str | None = None) -> Path:
    """Deja en entrada/r<ronda>/_meta.json con qué versión se recolectó."""
    tickets, minimo, maximo, archivos = _resumen_entrada(ronda)
    ruta = ENTRADA / f"r{ronda}" / "_meta.json"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    previo = {}
    if ruta.exists():
        try:
            previo = json.loads(ruta.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            previo = {}
    commit, sucio = _git()
    meta = {
        "ronda": ronda,
        "recoleccion": {
            "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "limite": limite,
            "lote": lote,
            "tickets": tickets,
            "min": minimo,
            "max": maximo,
            "archivos": archivos,
            "limpiador": _sha(REPO / "etl" / "analisis" / "cierre.py"),
            "prompt": _sha(next(p for p in (REPO / "config" / "reglas.local.txt",
                                             REPO / "etl" / "luna" / "reglas.template.txt")
                                 if p.exists())),
            "git_commit": commit,
            "git_dirty": sucio,
        },
    }
    if mes:
        meta["recoleccion"]["mes"] = mes
    for clave, valor in previo.items():
        meta.setdefault(clave, valor)
    ruta.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return ruta


def main() -> None:
    ap = argparse.ArgumentParser(description="Analiza tickets de cierre (solo lectura)")
    ap.add_argument("--limite", type=int, default=400, help="tickets a procesar")
    ap.add_argument("--desde", type=int, help="t.Id < desde (por defecto, el mínimo ya analizado)")
    ap.add_argument("--ronda", type=int, help="ronda de salida (por defecto, la siguiente)")
    ap.add_argument("--lote", type=int, default=35, help="tickets por archivo")
    ap.add_argument("--modelo", default=OLLAMA_LLM_MODEL)
    ap.add_argument("--umbral", type=float, default=0.65, help="confianza mínima para no revisar")
    ap.add_argument("--recolectar", "--preparar", dest="recolectar", action="store_true",
                    help="sin modelo: escribe entrada/r<ronda>/parte_NN.jsonl")
    ap.add_argument("--sin-escanear", action="store_true",
                    help="no escanea entrada/ (usar con --desde; para lotes largos)")
    ap.add_argument("--dry-run", action="store_true",
                    help="un solo lote, sin modelo y sin escribir archivos")
    ap.add_argument("--dir", help="carpeta base del circuito (default: temp\\Cloude o DELI_CLOUDE_DIR)")
    ap.add_argument("--mes", help="YYYY-MM (FechaCreacion); si falta, sale del nombre de la carpeta")
    ap.add_argument("--piso", type=int,
                    help="primer id del mes; si falta, se consulta")
    ap.add_argument("--pausa", type=float, default=float(os.environ.get("DELI_PAUSA") or 0),
                    help="segundos de descanso entre partes al recolectar, para no "
                         "acaparar la base (default: DELI_PAUSA o 0)")
    args = ap.parse_args()

    if args.sin_escanear and args.desde is None:
        raise SystemExit("--sin-escanear requiere --desde")

    _configurar_dir(args.dir)
    mes = (args.mes or "").strip() or cierre.mes_de_carpeta(DIR)
    if not mes:
        raise SystemExit("pasar --mes YYYY-MM (o una carpeta 2026-11 en --dir)")
    try:
        inicio_mes, fin_mes = cierre.rango_mes(mes)
    except ValueError as e:
        raise SystemExit(str(e)) from e

    DIR.mkdir(parents=True, exist_ok=True)
    PARTES.mkdir(parents=True, exist_ok=True)
    hechos = _ids_hechos()
    ronda = args.ronda or _ronda_siguiente()
    desde = args.desde if args.desde is not None else (min(hechos) if hechos else None)
    recolectados = set()
    if args.recolectar and not args.sin_escanear:
        recolectados = _ids_recolectados()
    if args.recolectar and args.desde is None and recolectados:
        desde = min(recolectados)

    if not args.recolectar and not args.dry_run:
        ok, mensaje = cierre.disponible(args.modelo)
        if not ok:
            raise SystemExit(f"{mensaje}\nSin Ollama usá --recolectar.")

    revisar = DIR / f"revisar_r{ronda}.jsonl"
    parte = _parte_siguiente(ronda)
    procesados = 0
    total_ok = 0
    total_revisar = 0
    total_vacios = 0
    primer_id = None
    ultimo_id = None
    inicio = time.time()

    extra = f" | mes {mes}"
    if args.recolectar:
        print(f"recolectando ronda {ronda} | desde "
              f"{desde if desde is not None else 'sin historial'}{extra} | {ENTRADA / f'r{ronda}'}")
    else:
        print(f"ronda {ronda} | desde {desde if desde is not None else 'sin historial'}"
              f"{extra} | modelo {args.modelo if not args.dry_run else 'sin modelo'}")

    with get_connection() as con:
        cur = con.cursor()
        piso = args.piso or 0
        if args.piso is None:
            rango = cierre.rango_ids_mes(cur, inicio_mes, fin_mes)
            piso = rango[0] if rango else 0
        while procesados < args.limite:
            pedido = min(args.lote, args.limite - procesados)
            brutos = _leer_ids(cur, pedido, desde, inicio_mes, fin_mes, piso)
            ids = list(dict.fromkeys(
                t for t in brutos if t not in hechos and t not in recolectados))
            if not ids:
                if not brutos:
                    break
                desde = min(brutos)
                continue
            primer_id = primer_id if primer_id is not None else max(ids)
            ultimo_id = min(ids)

            tickets = _leer_tickets(cur, ids)
            conversaciones = _leer_conversaciones(cur, ids)
            compactos = [
                cierre.compactar(t, *tickets.get(t, ("", "")), conversaciones.get(t, []))
                for t in ids
            ]

            if args.dry_run:
                for compacto in compactos:
                    print("=" * 78)
                    print(compacto["texto"])
                print(f"MIN_ID: {min(ids)} N: {len(ids)}")
                return

            if args.recolectar:
                ruta = ENTRADA / f"r{ronda}" / f"parte_{parte:02d}.jsonl"
                _escribir_jsonl(ruta, [cierre.fila_entrada(c) for c in compactos], modo="w")
                print(f"parte {parte}: {len(ids)} tickets | {ruta.stat().st_size} bytes | "
                      f"{ruta.name}")
                desde = min(ids)
                recolectados.update(ids)
                procesados += len(ids)
                parte += 1
                time.sleep(max(0.0, args.pausa))
                continue

            filas, dudosos = [], []
            for compacto in compactos:
                crudo = cierre.redactar(compacto["texto"], args.modelo)
                fila, motivo = cierre.normalizar(
                    cierre.parsear_json(crudo), compacto, args.umbral)
                filas.append(fila)
                if motivo:
                    dudosos.append({**fila, "motivo": motivo,
                                    "contexto": compacto["texto"][:1200]})

            ruta = PARTES / f"r{ronda}_parte_{parte:02d}.jsonl"
            _escribir_jsonl(ruta, filas, modo="w")
            if dudosos:
                _escribir_jsonl(revisar, dudosos, modo="a")

            vacios = sum(1 for f in filas if f["confianza"] == 0.0 and f["causa"] is None)
            total_ok += len(filas) - len(dudosos)
            total_revisar += len(dudosos)
            total_vacios += vacios
            print(f"parte {parte}: {len(ids)} tickets | ok {len(filas) - len(dudosos)} | "
                  f"a revisar {len(dudosos)} | sin contenido {vacios} -> {ruta.name}")

            desde = min(ids)
            hechos.update({t: ruta.name for t in ids})
            procesados += len(ids)
            parte += 1

    segundos = time.time() - inicio
    if args.recolectar:
        if procesados == 0:
            print("RECOLECTADO: 0 tickets (sin pendientes)")
            print(f"siguiente: {desde}")
            return
        meta = escribir_meta(ronda, args.limite, args.lote, mes)
        print(f"RECOLECTADO: {procesados} tickets en {segundos:.0f}s -> {ENTRADA / f'r{ronda}'}")
        print(f"rango: {primer_id if primer_id is not None else '-'}.."
              f"{ultimo_id if ultimo_id is not None else '-'} | siguiente: {desde}")
        print(f"meta: {meta}")
        print("siguiente: analizar los parte_*.jsonl con el modelo y escribir "
              f"partes/r{ronda}_parte_*.jsonl")
        return
    print(f"TOTAL: {procesados} tickets en {segundos:.0f}s | ok {total_ok} | "
          f"a revisar {total_revisar} | sin contenido {total_vacios}")
    if total_revisar:
        print(f"revisar: {revisar}")
    print(f"unir: py -I scripts/tandas.py unir {ronda}")


if __name__ == "__main__":
    main()
