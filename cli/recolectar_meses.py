"""Genera y recolecta las carpetas por mes.

Recorre los meses de `--desde` a `--hasta` (de mayor a menor), crea
`deli-cierre-etl/temp/Cloude/<YYYY-MM>/` y corre `cli.recolectar_todas --mes <mes>`
dentro de cada carpeta. Deja la salida en `<carpeta>/recolecta.log` y en
`recolecta_meses.log` de la raíz del circuito.

Uso:
    py -u -m cli.recolectar_meses
    py -u -m cli.recolectar_meses --desde 2026-11 --hasta 2018-12 --tanda 1000
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from etl.analisis import cierre

REPO = Path(__file__).resolve().parents[1]


def _meses(desde: str, hasta: str) -> list[str]:
    """Meses YYYY-MM de `desde` a `hasta`, inclusive, de mayor a menor."""
    inicio, _ = cierre.rango_mes(desde)
    fin, _ = cierre.rango_mes(hasta)
    anio, mes = inicio.year, inicio.month
    anio_fin, mes_fin = fin.year, fin.month
    salida: list[str] = []
    while (anio, mes) >= (anio_fin, mes_fin):
        salida.append(f"{anio:04d}-{mes:02d}")
        mes -= 1
        if mes == 0:
            mes, anio = 12, anio - 1
    return salida


def _escribir(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("a", encoding="utf-8") as archivo:
        archivo.write(texto + "\n")
    print(texto)


def main() -> None:
    ap = argparse.ArgumentParser(description="Recolecta todos los meses")
    ap.add_argument("--desde", default="2026-11", help="mes inicial YYYY-MM")
    ap.add_argument("--hasta", default="2018-12", help="mes final YYYY-MM (inclusive)")
    ap.add_argument("--tanda", type=int, default=1000, help="tickets por ronda")
    ap.add_argument("--base", help="carpeta base (default: temp\\Cloude o DELI_CLOUDE_DIR)")
    args = ap.parse_args()

    try:
        meses = _meses(args.desde.strip(), args.hasta.strip())
    except ValueError as e:
        raise SystemExit(str(e)) from e
    if not meses:
        raise SystemExit("rango de meses vacío (desde debe ser >= hasta)")

    base = cierre.carpeta_cloude(args.base)
    base.mkdir(parents=True, exist_ok=True)
    log_global = base / "recolecta_meses.log"
    _escribir(log_global, f"INICIO {datetime.now().isoformat(timespec='seconds')}"
                          f" | meses {args.desde} -> {args.hasta} | tanda {args.tanda}")

    entorno = dict(os.environ)
    entorno["PYTHONIOENCODING"] = "utf-8"
    for mes in meses:
        carpeta = base / mes
        carpeta.mkdir(parents=True, exist_ok=True)
        log_mes = carpeta / "recolecta.log"
        _escribir(log_global, f"=== mes {mes} {datetime.now().isoformat(timespec='seconds')} ===")
        comando = [
            sys.executable, "-u", "-m", "cli.recolectar_todas",
            "--tanda", str(args.tanda), "--mes", mes,
            "--dir", str(carpeta), "--sin-total",
        ]
        with subprocess.Popen(
                comando, cwd=REPO, env=entorno, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace") as proceso:
            for linea in proceso.stdout:
                _escribir(log_mes, linea.rstrip("\n"))
                _escribir(log_global, linea.rstrip("\n"))
        if proceso.returncode != 0:
            _escribir(log_global, f"ERROR mes {mes}: exit {proceso.returncode}")

    _escribir(log_global, f"FIN {datetime.now().isoformat(timespec='seconds')}")


if __name__ == "__main__":
    main()
