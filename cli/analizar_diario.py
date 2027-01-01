"""Analiza y carga los tickets resueltos que todavía no tienen análisis.

    py -u -m cli.analizar_diario --limite 25            simula (llama al modelo, no escribe)
    py -u -m cli.analizar_diario --limite 25 --aplicar  carga

Toma los resueltos desde CIERRE_DESDE (2026-12-01) con al menos 2 días. En Azure
lo corre el timer `cierre_diario` de la Function App.
"""
from __future__ import annotations

import argparse
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from etl.dominios.cierre.diario import correr


def main() -> None:
    ap = argparse.ArgumentParser(description="Cierre diario con gpt-6-luna")
    ap.add_argument("--limite", type=int, default=1500)
    ap.add_argument("--minutos", type=int, default=150)
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()
    conteo = correr(limite=args.limite, minutos=args.minutos, aplicar=args.aplicar)
    print("resumen:", conteo)
    if not args.aplicar:
        print("Dry-run: no se escribio nada. Usa --aplicar.")
    # Que el timer quede en error si fallo buena parte.
    if conteo["errores"] > max(10, conteo["pendientes"] // 10):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
