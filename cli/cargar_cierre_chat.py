"""Carga el resultado del analisis hecho en el chat de Claude.

Lee un archivo JSONL con una linea por ticket:
    {"ticket": 123, "causa": "...", "accion": "...", "resuelto": "si", "confianza": 0.8}

Para cada ticket:
  - embebe la causa (Foundry 768),
  - compara contra los patrones,
  - escribe Decision, Diagnostico de cierre y arista (solo si sim >= 0.65).

Idempotente: salta los tickets que ya tienen decision.

Uso:
    py -u -m cli.cargar_cierre_chat --archivo ..\\temp\\lote1.jsonl
    py -u -m cli.cargar_cierre_chat --archivo ..\\temp\\lote1.jsonl --aplicar
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pyodbc

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from etl.conn.db import get_connection
from etl.dominios.resolucion.decisiones import (
    EmbeddingError,
    decision_cierre,
    guardar_arista,
    guardar_decision,
)
from etl.dominios.resolucion.fusiones import vincular_fusiones
from etl.dominios.resolucion.clasificacion import guardar_clasificacion
from etl.dominios.resolucion.modalidad import guardar_modalidad
from etl.dominios.resolucion.proyeccion import proyectar_ticket
from etl.dominios.resolucion.tablas import vincular_tablas

MAX_SIN_EMBEDDING = 3  # tickets seguidos sin embedding antes de cortar la ronda


def _ya_tiene_decision(cur, ticket: int) -> bool:
    """True si el ticket ya tiene una Decision (de cualquier diagnostico)."""
    cur.execute("""
        SELECT TOP 1 1
        FROM resolucion.Diagnostico d WITH (NOLOCK)
        JOIN resolucion.Decision de WITH (NOLOCK) ON de.DiagnosticoId = d.Id
        WHERE d.TicketId = ?
    """, ticket)
    return cur.fetchone() is not None


def _es_error_conexion(e: Exception) -> bool:
    estado = str(e.args[0]) if getattr(e, "args", None) else ""
    texto = str(e)
    return (estado.startswith("08") or "Communication link failure" in texto
            or "TCP Provider" in texto or "Login timeout" in texto)


def _leer(ruta: Path) -> list[dict]:
    salida = []
    for i, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        linea = linea.strip()
        if not linea.startswith("{"):
            continue
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError:
            print(f"  [aviso] linea {i} no es JSON valido; se salta")
            continue
        if "ticket" not in dato:
            continue
        salida.append(dato)
    return salida


def _marcar_resuelto(cur, diag_id: int, dato: dict) -> None:
    """Guarda si quedó resuelto en el diagnóstico de cierre."""
    valor = {"si": 1, "no": 0}.get((dato.get("resuelto") or "").strip().lower())
    cur.execute(
        "UPDATE resolucion.Diagnostico SET EsResuelto = ? WHERE Id = ?",
        valor, diag_id)


def _ronda_de_archivo(ruta: Path) -> int | None:
    nombre = ruta.stem
    if nombre == "diagnosticos":
        return 1
    if nombre.startswith("diagnosticos_"):
        sufijo = nombre[len("diagnosticos_"):]
        if sufijo.isdigit():
            return int(sufijo)
    return None


def _carpeta_base(ruta: Path) -> Path:
    """Carpeta del circuito del archivo (raíz de temp\\Cloude o carpeta-mes)."""
    base = ruta.resolve().parent
    if base.name.lower() == "cargados":
        base = base.parent
    return base


def _actualizar_meta(ronda: int | None, ruta: Path, conteo: dict, autor: str) -> None:
    """Deja el resumen de la carga en entrada/r<ronda>/_meta.json, si existe."""
    if ronda is None:
        return
    meta_ruta = _carpeta_base(ruta) / "entrada" / f"r{ronda}" / "_meta.json"
    if not meta_ruta.exists():
        return
    try:
        meta = json.loads(meta_ruta.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return
    meta["carga"] = {
        "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "archivo": ruta.name,
        "autor": autor,
        "conteo": conteo,
    }
    meta_ruta.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


def _marcar_cargados(cur, datos: list[dict]) -> None:
    """Marca en resolucion.AnalisisTicket los tickets que ya se cargaron."""
    ids = [int(d["ticket"]) for d in datos if isinstance(d.get("ticket"), int)]
    if not ids:
        return
    cur.execute("SELECT OBJECT_ID(?, ?)", "resolucion.AnalisisTicket", "U")
    if cur.fetchone()[0] is None:
        return
    marcas = ", ".join(["?"] * len(ids))
    cur.execute(
        "UPDATE resolucion.AnalisisTicket "
        "SET CargadoEn = COALESCE(CargadoEn, SYSUTCDATETIME()) "
        f"WHERE TicketId IN ({marcas})", ids)


def main() -> None:
    ap = argparse.ArgumentParser(description="Carga el cierre analizado en el chat")
    ap.add_argument("--archivo", required=True, help="JSONL con una linea por ticket")
    ap.add_argument("--aplicar", action="store_true", help="escribe (default: dry-run)")
    ap.add_argument("--autor", default="claude:chat")
    ap.add_argument("--reintentos", type=int, default=4,
                    help="reintentos por ticket si falla la conexion SQL o el embedding")
    args = ap.parse_args()

    ruta = Path(args.archivo)
    if not ruta.exists():
        raise SystemExit(f"no existe {ruta}")

    ronda = _ronda_de_archivo(ruta)
    datos = _leer(ruta)
    print(f"tickets en el archivo: {len(datos)}")

    reintentos = max(1, args.reintentos)
    conteo = {"nuevo": 0, "salteado": 0, "error": 0}
    cargados_ok = []
    sin_embedding_seguidos = 0
    con = get_connection()
    cur = con.cursor()
    try:
        for i, dato in enumerate(datos, 1):
            ticket = int(dato["ticket"])
            for intento in range(1, reintentos + 1):
                try:
                    if _ya_tiene_decision(cur, ticket):
                        conteo["salteado"] += 1
                        print(f"  [{i}/{len(datos)}] {ticket}: salteado (ya tiene decision)")
                        break
                    # Sin causa no hay Diagnostico que crear (p. ej. solo fusion).
                    causa = (dato.get("causa") or "").strip()
                    if not causa:
                        conteo["salteado"] += 1
                        print(f"  [{i}/{len(datos)}] {ticket}: salteado (sin causa)")
                        break
                    comentario = causa
                    if args.aplicar:
                        comentario, arista, sim = decision_cierre(cur, ticket, dato)
                        cur.execute(
                            "SELECT MAX(Id) FROM resolucion.Diagnostico "
                            "WHERE TicketId = ? AND Modelo = ?", ticket, "cierre")
                        diag_id = int(cur.fetchone()[0])
                        _marcar_resuelto(cur, diag_id, dato)
                        guardar_decision(cur, diag_id, "nuevo", comentario, args.autor)
                        guardar_modalidad(
                            cur, ticket, dato.get("modalidad"),
                            fuente="cierre", confianza=dato.get("confianza"))
                        guardar_clasificacion(cur, ticket, dato, fuente="cierre")
                        if arista:
                            guardar_arista(cur, ticket, arista, sim, "cierre")
                        proyectar_ticket(cur, ticket)
                        con.commit()
                    conteo["nuevo"] += 1
                    cargados_ok.append({"ticket": ticket})
                    sin_embedding_seguidos = 0
                    print(f"  [{i}/{len(datos)}] {ticket}: nuevo {comentario[:70]}")
                    break
                except Exception as e:  # noqa: BLE001
                    try:
                        con.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    es_conexion = isinstance(e, pyodbc.Error) and _es_error_conexion(e)
                    if es_conexion and intento < reintentos:
                        espera = 2 * intento
                        print(f"  [{i}/{len(datos)}] {ticket}: conexion SQL caida "
                              f"({str(e)[:60]}); reconecto y reintento "
                              f"{intento + 1}/{reintentos} en {espera}s")
                        time.sleep(espera)
                        try:
                            con.close()
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            con = get_connection()
                            cur = con.cursor()
                        except Exception as e2:  # noqa: BLE001
                            print(f"  [{i}/{len(datos)}] {ticket}: no reconecta "
                                  f"({str(e2)[:60]})")
                        continue
                    es_embedding = isinstance(e, EmbeddingError)
                    if es_embedding and intento < reintentos:
                        espera = 10 * intento
                        print(f"  [{i}/{len(datos)}] {ticket}: {e}; reintento "
                              f"{intento + 1}/{reintentos} en {espera}s")
                        time.sleep(espera)
                        continue
                    if es_embedding:
                        sin_embedding_seguidos += 1
                    conteo["error"] += 1
                    print(f"  [{i}/{len(datos)}] {ticket}: error {str(e)[:100]}")
                    if es_conexion:
                        # sin conexion: intentar reconectar para seguir con el resto
                        try:
                            con.close()
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            con = get_connection()
                            cur = con.cursor()
                        except Exception:  # noqa: BLE001
                            pass
                    break
            if sin_embedding_seguidos >= MAX_SIN_EMBEDDING:
                print(f"CORTE: {sin_embedding_seguidos} tickets seguidos sin embedding; "
                      "quedan sin decidir y se retoman al volver a cargar")
                break
    finally:
        # Tablas y fusiones se vinculan para todo el archivo, tambien lo salteado.
        try:
            con_tablas = get_connection()
            try:
                creadas, sin_catalogo = vincular_tablas(con_tablas.cursor(), datos)
                fusiones = vincular_fusiones(con_tablas.cursor(), datos)
                if args.aplicar:
                    con_tablas.commit()
                else:
                    con_tablas.rollback()
                print(f"tablas vinculadas: {creadas} | fusiones vinculadas: {fusiones}")
                if sin_catalogo:
                    print(f"  [aviso] tablas fuera del catalogo: {sorted(sin_catalogo)}")
            finally:
                con_tablas.close()
        except Exception as e:  # noqa: BLE001
            conteo["error"] += 1  # el archivo queda pendiente y se reintenta
            print(f"error al vincular tablas o fusiones: {str(e)[:120]}")
        print("resumen:", conteo)
        if not args.aplicar:
            print("Dry-run: no se escribio nada. Usa --aplicar.")
        else:
            try:
                _actualizar_meta(ronda, ruta, conteo, args.autor)
                _marcar_cargados(cur, cargados_ok)
                con.commit()
            except Exception as e:  # noqa: BLE001
                print(f"aviso: no se pudo guardar el cierre del archivo: {str(e)[:120]}")
        try:
            con.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
