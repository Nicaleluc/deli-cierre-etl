"""Recolecta todas las rondas pendientes en tandas fijas, con progreso.

Corre `cli.analizar_cierre --recolectar` ronda por ronda, avanando el `--desde`
con el mínimo de la ronda anterior, y muestra por qué ticket va y cuánto falta.
Pensado para dejarlo en una ventana de CMD.

Uso:
    py -u -m cli.recolectar_todas --tanda 2 --mes 2026-11 --limite-rondas 1 --sin-total
    py -u -m cli.recolectar_todas --tanda 1000 --mes 2026-11 --dir temp\\Cloude\\2026-11
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from etl.analisis import cierre
from etl.conn.db import get_connection

DIR = cierre.carpeta_cloude(None)
REPO = Path(__file__).resolve().parents[1]
ESTADO = DIR / "recolecta_estado.json"
PROGRESO = DIR / "recolecta_progreso.txt"


def _configurar_dir(valor: str | None = None) -> None:
    """Fija la carpeta base (--dir / DELI_CLOUDE_DIR / temp\\Cloude)."""
    global DIR, ESTADO, PROGRESO
    DIR = cierre.carpeta_cloude(valor)
    ESTADO = DIR / "recolecta_estado.json"
    PROGRESO = DIR / "recolecta_progreso.txt"

def _dur(segundos: float) -> str:
    segundos = int(max(0, segundos))
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    return f"{horas}:{minutos:02d}:{seg:02d}" if horas else f"{minutos}:{seg:02d}"


def _pendientes(desde: int, inicio, fin) -> int:
    with get_connection() as con:
        cur = con.cursor()
        cur.execute(cierre.SQL_CONTAR_DESDE, cierre.parametros_conteo(inicio, fin, desde))
        return int(cur.fetchone()[0])


def _ultimo_hecho() -> int | None:
    ids = {}
    for ruta in (list(DIR.glob("diagnosticos*.jsonl")) +
                 list((DIR / "cargados").glob("diagnosticos*.jsonl")) +
                 list((DIR / "partes").glob("*.jsonl"))):
        for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
            try:
                ticket = json.loads(linea).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                ids.setdefault(ticket, 1)
    return min(ids) if ids else None


def _ronda_siguiente() -> int:
    maxima = 0
    for carpeta in (DIR, DIR / "cargados"):
        if (carpeta / "diagnosticos.jsonl").exists():
            maxima = max(maxima, 1)
        for ruta in carpeta.glob("diagnosticos_*.jsonl"):
            sufijo = ruta.stem.split("_")[-1]
            if sufijo.isdigit():
                maxima = max(maxima, int(sufijo))
    for ruta in (DIR / "partes").glob("r*_parte_*.jsonl"):
        numero = ruta.name.split("_")[0][1:]
        if numero.isdigit():
            maxima = max(maxima, int(numero))
    for ruta in (DIR / "entrada").glob("r*/parte_*.jsonl"):
        numero = ruta.parent.name[1:]
        if numero.isdigit():
            maxima = max(maxima, int(numero))
    return maxima + 1


def _min_de(partes: list[Path]) -> int | None:
    ids = []
    for parte in partes:
        for linea in parte.read_text(encoding="utf-8-sig").splitlines():
            try:
                ticket = json.loads(linea).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                ids.append(ticket)
    return min(ids) if ids else None


def _estado_entrada() -> tuple[int, int] | None:
    """Ronda y desde para continuar: la última carpeta, completa o a medias."""
    carpetas = [p for p in (DIR / "entrada").glob("r*") if p.name[1:].isdigit()]
    if not carpetas:
        return None
    ultima = sorted(carpetas, key=lambda p: int(p.name[1:]))[-1]
    partes = sorted(ultima.glob("parte_*.jsonl"))
    minimo = _min_de(partes)
    if minimo is None:
        return None
    ronda = int(ultima.name[1:])
    if (ultima / "_meta.json").exists():
        ronda += 1
    return ronda, minimo


def _rango_mes_ids(inicio, fin) -> tuple[int, int] | None:
    with get_connection() as con:
        return cierre.rango_ids_mes(con.cursor(), inicio, fin)


def _correr_ronda(ronda: int, desde: int, tanda: int, mes: str,
                  piso: int = 0) -> tuple[int, int, str]:
    comando = [
        sys.executable, "-u", "-m", "cli.analizar_cierre",
        "--recolectar", "--ronda", str(ronda),
        "--limite", str(tanda), "--lote", "35",
        "--desde", str(desde), "--sin-escanear",
        "--dir", str(DIR.resolve()),
        "--mes", mes, "--piso", str(piso),
    ]
    # Se reenvía línea a línea: una ronda tarda y la ventana no puede quedar muda.
    lineas: list[str] = []
    with subprocess.Popen(comando, cwd=REPO, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace") as proceso:
        for linea in proceso.stdout:
            print(linea, end="", flush=True)
            lineas.append(linea)
    salida = "".join(lineas)
    if proceso.returncode != 0:
        return -1, desde, salida[-1500:]
    encontrado = re.search(r"RECOLECTADO: (\d+) tickets", salida)
    siguiente = re.search(r"siguiente: (\d+)", salida)
    if not encontrado:
        return -1, desde, salida[-1500:]
    return int(encontrado.group(1)), (int(siguiente.group(1)) if siguiente else desde), ""


def main() -> None:
    ap = argparse.ArgumentParser(description="Recolecta todas las rondas pendientes")
    ap.add_argument("--tanda", type=int, default=1000, help="tickets por ronda")
    ap.add_argument("--ronda", type=int, help="ronda inicial (default: la siguiente)")
    ap.add_argument("--desde", type=int, help="t.Id < desde (default: mínimo ya analizado)")
    ap.add_argument("--limite-rondas", type=int, default=0, help="0 = todas")
    ap.add_argument("--sin-total", action="store_true", help="no cuenta pendientes al inicio")
    ap.add_argument("--dir", help="carpeta base del circuito (default: temp\\Cloude o DELI_CLOUDE_DIR)")
    ap.add_argument("--mes", help="YYYY-MM (FechaCreacion); si falta, sale del nombre de la carpeta")
    args = ap.parse_args()

    _configurar_dir(args.dir)
    mes = (args.mes or "").strip() or cierre.mes_de_carpeta(DIR)
    if not mes:
        raise SystemExit("pasar --mes YYYY-MM (o una carpeta 2026-11 en --dir)")
    try:
        inicio_mes, fin_mes = cierre.rango_mes(mes)
    except ValueError as e:
        raise SystemExit(str(e)) from e

    DIR.mkdir(parents=True, exist_ok=True)
    previo = {}
    if ESTADO.exists() and args.ronda is None and args.desde is None:
        try:
            previo = json.loads(ESTADO.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            previo = {}

    ronda = args.ronda or previo.get("ronda") or _ronda_siguiente()
    desde = args.desde if args.desde is not None else (
        previo.get("desde") or _ultimo_hecho())
    if args.ronda is None and args.desde is None and not previo:
        continuar = _estado_entrada()
        if continuar:
            ronda, desde = continuar
    print(f"calculando rango de ids de {mes}...", flush=True)
    rango = _rango_mes_ids(inicio_mes, fin_mes)
    if rango is None:
        print(f"FIN: {mes} no tiene tickets")
        return
    piso, techo = rango
    # Ni más arriba ni más abajo que el mes: fuera de ahí no hay nada que leer.
    desde = techo + 1 if desde is None else min(desde, techo + 1)
    acumulado = int(previo.get("acumulado") or 0)
    total = None if args.sin_total else _pendientes(desde, inicio_mes, fin_mes)
    print(f"inicio {datetime.now():%Y-%m-%d %H:%M:%S} | ronda {ronda} | desde {desde}"
          f" | mes {mes} | {DIR}")
    print(f"rango de ids: {desde} -> {piso} | pendientes: "
          f"{total if total is not None else 'n/d'}")

    rondas_hechas = 0
    inicio = time.time()
    while args.limite_rondas == 0 or rondas_hechas < args.limite_rondas:
        cantidad, siguiente, error = _correr_ronda(
            ronda, desde, args.tanda, mes, piso)
        if cantidad < 0:
            print(f"ERROR en ronda {ronda}:\n{error}")
            break
        if cantidad == 0:
            print(f"ronda {ronda}: sin tickets. Fin.")
            break

        acumulado += cantidad
        rondas_hechas += 1
        desde = siguiente
        transcurrido = time.time() - inicio
        if total:
            avance = acumulado / max(1, total)
            eta = transcurrido / max(1, acumulado) * max(0, total - acumulado)
            extra = (f" | {acumulado}/{total} ({avance * 100:.1f}%)"
                     f" | restante {_dur(eta)}")
        else:
            extra = ""
        linea = (f"ronda {ronda}: {cantidad} tickets | id {desde}{extra}"
                 f" | {_dur(transcurrido)}")
        print(linea)
        PROGRESO.write_text(linea + "\n", encoding="utf-8")
        ESTADO.write_text(json.dumps({
            "ronda": ronda + 1, "desde": desde, "acumulado": acumulado,
            "fecha": datetime.now().isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        ronda += 1

    print(f"FIN: {rondas_hechas} rondas | {acumulado} tickets acumulados | "
          f"id final {desde} | {_dur(time.time() - inicio)}")
    if total:
        print(f"  de {total} pendientes; el resto no tiene respuesta tecnica")
    ESTADO.write_text(json.dumps({
        "ronda": ronda, "desde": desde, "acumulado": acumulado,
        "terminado": True, "fecha": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
