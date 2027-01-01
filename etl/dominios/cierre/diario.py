"""Cierre diario: toma los tickets resueltos sin analizar, los pasa por el modelo
y los carga con las mismas funciones que la carga por lotes.

No se analizan las llamadas perdidas, los fusionados en otro ticket ni los que no
tienen respuesta del técnico: solo se guarda la fusión y quedan registrados.

Un ticket sin conversaciones en la base se confirma en Freshdesk: si tampoco
tiene, se registra sin análisis; si tiene, se le pide al importador que las baje
y se analiza en otra corrida. Ninguno queda pendiente para siempre.

Si el ticket está en `freshdesk.TicketPendiente` (descarga sin terminar) se
espera hasta 7 días desde que se resolvió; después se analiza con lo que haya.

Si la solución es clara y ningún artículo la explica, el modelo propone uno y se
guarda en `conocimiento.Sugerencia` para revisarlo.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

from cli.cargar_cierre_chat import _marcar_cargados, _marcar_resuelto, _ya_tiene_decision
from cli.registrar_analisis import SQL_MERGE, _entero
from etl.analisis import cierre
from etl.conn.db import get_connection
from etl.dominios.cierre import enlaces, repositorio
from etl.dominios.resolucion.clasificacion import guardar_clasificacion
from etl.dominios.resolucion.decisiones import (
    EmbeddingError, decision_cierre, guardar_arista, guardar_decision)
from etl.dominios.resolucion.modalidad import guardar_modalidad
from etl.dominios.resolucion.proyeccion import proyectar_ticket
from etl.fuentes import freshdesk
from etl.luna import modelo

DESDE = "2026-12-01"
ESPERA_DIAS = 2          # por si el cliente lo reabre
ESPERA_DESCARGA_DIAS = 7  # tope de espera si la descarga sigue pendiente
LOTE = 25
CONF_ARTICULO = 0.6
CONF_SUGERENCIA = 0.8
AUTOR = "luna:diario"

# Primero los candidatos por fecha (con índice) y recién después sus datos: recorrer
# todos los tickets resueltos tarda minutos.
SQL_PENDIENTES = """
WITH c AS (
    SELECT TicketId FROM freshdesk.TicketEvento WITH (NOLOCK)
    WHERE EstadoId IN (4, 5) AND OcurridoEn >= ?
    UNION
    SELECT Id FROM freshdesk.Ticket WITH (NOLOCK)
    WHERE FechaCreacion >= ? AND EstadoId IN (4, 5)
), r AS (
    SELECT e.TicketId, MIN(e.OcurridoEn) AS Resuelto
    FROM c JOIN freshdesk.TicketEvento e WITH (NOLOCK)
      ON e.TicketId = c.TicketId AND e.EstadoId IN (4, 5)
    GROUP BY e.TicketId
)
SELECT TOP (?) t.Id, t.Asunto
FROM c
JOIN freshdesk.Ticket t WITH (NOLOCK) ON t.Id = c.TicketId
LEFT JOIN r ON r.TicketId = t.Id
WHERE t.EstadoId IN (4, 5)
  AND COALESCE(r.Resuelto, t.FechaCreacion) >= ?
  AND COALESCE(r.Resuelto, t.FechaCreacion) <= ?
  AND NOT EXISTS (SELECT 1 FROM resolucion.AnalisisTicket a WHERE a.TicketId = t.Id)
  AND NOT EXISTS (SELECT 1 FROM resolucion.Diagnostico d
                  WHERE d.TicketId = t.Id AND d.Modelo = 'cierre')
ORDER BY COALESCE(r.Resuelto, t.FechaCreacion), t.Id
OPTION (RECOMPILE)
"""

# Descargas sin terminar de tickets resueltos hace poco: se esperan para no
# analizarlos a medias. Aparte de la consulta grande, que así no se vuelve más lenta.
SQL_ESPERAN = """
SELECT p.TicketId
FROM freshdesk.TicketPendiente p WITH (NOLOCK)
JOIN freshdesk.Ticket t WITH (NOLOCK) ON t.Id = p.TicketId
WHERE COALESCE((SELECT MIN(e.OcurridoEn) FROM freshdesk.TicketEvento e WITH (NOLOCK)
                WHERE e.TicketId = p.TicketId AND e.EstadoId IN (4, 5)),
               t.FechaCreacion) > ?
"""

# El vector del ticket va en una variable: con el join directo tarda minutos.
SQL_ARTICULOS = """
SET NOCOUNT ON;
DECLARE @v VECTOR(768), @m NVARCHAR(200);
SELECT TOP 1 @v = Vector, @m = Modelo
FROM observacion.Vectorizacion WITH (NOLOCK) WHERE TicketId = ?;
SELECT TOP 5 a.Id, a.Titulo, x.d
FROM (SELECT v.ArticuloId, MIN(VECTOR_DISTANCE('cosine', v.Vector, @v)) AS d
      FROM conocimiento.Vectorizacion v WITH (NOLOCK)
      WHERE @v IS NOT NULL AND v.Modelo = @m AND v.Dimension = 768
      GROUP BY v.ArticuloId) x
JOIN conocimiento.Articulo a WITH (NOLOCK) ON a.Id = x.ArticuloId
ORDER BY x.d
"""


def sin_analisis(ticket: int, asunto: str, compacto: dict, fusiones: list) -> bool:
    return ("llamada perdida" in (asunto or "").lower()
            or any(origen == ticket for origen, _ in fusiones)
            or not compacto["tiene_tecnico"])


def falta_descarga(ticket: int, asunto: str, convs: list) -> bool | None:
    """False: se puede registrar. True: Freshdesk tiene conversaciones que no están
    en la base. None: no se pudo consultar, se reintenta en otra corrida."""
    if convs or "llamada perdida" in (asunto or "").lower():
        return False
    return freshdesk.tiene_conversaciones(ticket)


def _pedir_descarga(cur, ticket: int) -> None:
    """El importador de Freshdesk relee los tickets de `TicketPendiente`."""
    cur.execute(
        "INSERT INTO freshdesk.TicketPendiente (TicketId, Motivo, Fecha) "
        "SELECT ?, 'cierre_diario: sin conversaciones', SYSUTCDATETIME() "
        "WHERE NOT EXISTS (SELECT 1 FROM freshdesk.TicketPendiente WHERE TicketId = ?)",
        ticket, ticket)


def _pendientes(cur, limite: int) -> list[tuple]:
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    hasta = ahora - timedelta(days=ESPERA_DIAS)
    tope = ahora - timedelta(days=ESPERA_DESCARGA_DIAS)
    desde = datetime.fromisoformat(os.getenv("CIERRE_DESDE") or DESDE)
    cur.execute(SQL_ESPERAN, tope)
    esperan = {int(f[0]) for f in cur.fetchall()}
    cur.execute(SQL_PENDIENTES, desde, desde, limite, desde, hasta)
    return [(int(f[0]), f[1]) for f in cur.fetchall() if int(f[0]) not in esperan]


def _descripciones(cur, ids: list[int]) -> dict[int, str]:
    cur.execute("SELECT Id, CAST(Descripcion AS NVARCHAR(MAX)) FROM freshdesk.Ticket "
                "WITH (NOLOCK) WHERE Id IN (" + cierre.marcadores(len(ids)) + ")", ids)
    return {int(f[0]): f[1] for f in cur.fetchall()}


def _conversaciones(cur, ids: list[int]) -> dict[int, list[dict]]:
    cur.execute(cierre.SQL_CONVERSACIONES + cierre.marcadores(len(ids))
                + ") ORDER BY TicketId, CreadoEn", ids)
    salida: dict[int, list[dict]] = {i: [] for i in ids}
    for ticket, entrante, privada, cuerpo in cur.fetchall():
        salida[int(ticket)].append({"de_cliente": bool(entrante),
                                    "nota_privada": bool(privada), "texto": cuerpo or ""})
    return salida


def _cargar(cur, ticket: int, dato: dict) -> None:
    """Igual que la carga por lotes (`cli.cargar_cierre_chat`)."""
    comentario, arista, sim = decision_cierre(cur, ticket, dato)
    cur.execute("SELECT MAX(Id) FROM resolucion.Diagnostico "
                "WHERE TicketId = ? AND Modelo = ?", ticket, "cierre")
    diag_id = int(cur.fetchone()[0])
    _marcar_resuelto(cur, diag_id, dato)
    guardar_decision(cur, diag_id, "nuevo", comentario, AUTOR)
    guardar_modalidad(cur, ticket, dato.get("modalidad"), fuente="cierre",
                      confianza=dato.get("confianza"))
    guardar_clasificacion(cur, ticket, dato, fuente="cierre")
    if arista:
        guardar_arista(cur, ticket, arista, sim, "cierre")


def _enlazar(cur, ticket: int, notas: list[str], tablas: dict, articulos: list[int],
             conteo: dict) -> None:
    pendientes = (
        [("ticket_ticket", o, "ticket", str(d), 0.95, "nota de fusion")
         for o, d in enlaces.fusiones(ticket, notas)]
        + [("ticket_objeto", ticket, "tabla", c, 0.8, "tabla citada en SQL del tecnico")
           for c in enlaces.objetos_desde_sql(notas, tablas)]
        + [("ticket_conocimiento", ticket, "conocimiento", str(i), 0.7,
            "articulo indicado en el analisis") for i in articulos])
    for tipo, origen, destino_tipo, destino, conf, evidencia in pendientes:
        if not repositorio.asegurar_nodo_ticket(cur, origen) or (
                destino_tipo == "ticket"
                and not repositorio.asegurar_nodo_ticket(cur, int(destino))):
            continue
        if repositorio.guardar_relacion(cur, tipo, origen, destino_tipo, destino,
                                        conf, evidencia):
            conteo[tipo] += 1
            repositorio.proyectar_ticket(cur, origen)


def sugerencia(dato: dict, articulos: list[int]) -> tuple[str, str] | None:
    """(título, resumen) del artículo que falta, o None. Solo de soluciones claras
    que ningún artículo existente explica."""
    propuesta = dato.get("articulo_sugerido")
    if (articulos or not isinstance(propuesta, dict) or not dato.get("accion")
            or dato.get("resuelto") == "no" or _confianza(dato) < CONF_SUGERENCIA):
        return None
    titulo = str(propuesta.get("titulo") or "").strip()[:200]
    resumen = str(propuesta.get("resumen") or "").strip()[:1000]
    return (titulo, resumen) if titulo and resumen else None


def _guardar_sugerencia(cur, ticket: int, titulo: str, resumen: str) -> None:
    """Queda para revisar: el chat y la búsqueda no leen esta tabla."""
    cur.execute(
        "INSERT INTO conocimiento.Sugerencia (TicketId, Titulo, Resumen, Autor) "
        "SELECT ?, ?, ?, ? WHERE NOT EXISTS "
        "(SELECT 1 FROM conocimiento.Sugerencia WHERE TicketId = ?)",
        ticket, titulo, resumen, AUTOR, ticket)


def _registrar(cur, ticket: int, dato: dict) -> None:
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    valores = (ticket, modelo.modelo(), AUTOR,
               round(float(dato.get("confianza") or 0), 2),
               _entero(dato.get("resuelto")), ahora, ahora)
    cur.execute(SQL_MERGE, *valores, *valores)
    _marcar_cargados(cur, [{"ticket": ticket}])


def _confianza(dato: dict) -> float:
    try:
        return max(0.0, min(1.0, float(dato.get("confianza"))))
    except (TypeError, ValueError):
        return 0.0


def correr(limite: int = 1500, minutos: int = 150, aplicar: bool = False) -> dict:
    fin = time.time() + minutos * 60
    conteo = {"pendientes": 0, "analizados": 0, "sin_analisis": 0, "sin_respuesta": 0,
              "errores": 0, "esperan_descarga": 0, "ticket_ticket": 0, "ticket_objeto": 0,
              "ticket_conocimiento": 0, "sugerencias": 0}
    con = get_connection()
    cur = con.cursor()
    try:
        pendientes = _pendientes(cur, limite)
        conteo["pendientes"] = len(pendientes)
        tablas = repositorio.tablas_conocidas(cur)
        sin_embedding = 0
        for k in range(0, len(pendientes), LOTE):
            if time.time() > fin or sin_embedding >= 3:
                break
            lote = pendientes[k:k + LOTE]
            convs = _conversaciones(cur, [t for t, _ in lote])
            descripciones = _descripciones(cur, [t for t, _ in lote])
            filas, candidatos, notas, vacios = [], {}, {}, []
            for ticket, asunto in lote:
                falta = falta_descarga(ticket, asunto, convs[ticket])
                if falta is None or falta:
                    conteo["esperan_descarga"] += 1
                    if falta and aplicar:
                        _pedir_descarga(cur, ticket)
                    continue
                compacto = cierre.compactar(ticket, asunto, descripciones.get(ticket), convs[ticket])
                notas[ticket] = [c["texto"] for c in convs[ticket] if not c["de_cliente"]]
                if sin_analisis(ticket, asunto, compacto,
                                enlaces.fusiones(ticket, notas[ticket])):
                    vacios.append(ticket)
                    continue
                cur.execute(SQL_ARTICULOS, ticket)
                candidatos[ticket] = {int(f[0]): f[1] for f in cur.fetchall()}
                fila = cierre.fila_entrada(compacto)
                fila["articulos_candidatos"] = [
                    {"id": i, "titulo": t} for i, t in candidatos[ticket].items()]
                filas.append(fila)
            con.commit()

            respuestas = modelo.analizar(filas) if filas else {}
            conteo["sin_respuesta"] += sum(f["ticket"] not in respuestas for f in filas)

            for ticket in vacios + [f["ticket"] for f in filas if f["ticket"] in respuestas]:
                vacio = ticket in vacios
                dato = {} if vacio else dict(respuestas[ticket])
                dato["ticket"] = ticket
                dato["confianza"] = 0.0 if vacio else _confianza(dato)
                articulos = []
                if not vacio and dato["confianza"] >= CONF_ARTICULO:
                    propuestos = dato.get("conocimiento")
                    if isinstance(propuestos, list):
                        articulos = [i for i in dict.fromkeys(
                            x for x in propuestos if isinstance(x, int))
                            if i in candidatos[ticket]][:3]
                causa = str(dato.get("causa") or "").strip()
                propuesta = sugerencia(dato, articulos) if causa else None
                if not aplicar:
                    conteo["sugerencias"] += bool(propuesta)
                    conteo["sin_analisis" if vacio or not causa else "analizados"] += 1
                    continue
                try:
                    if causa and not _ya_tiene_decision(cur, ticket):
                        _cargar(cur, ticket, dato)
                    _enlazar(cur, ticket, notas[ticket], tablas, articulos, conteo)
                    if causa:
                        proyectar_ticket(cur, ticket)
                    if propuesta:
                        _guardar_sugerencia(cur, ticket, *propuesta)
                    _registrar(cur, ticket, dato)
                    con.commit()
                    conteo["sugerencias"] += bool(propuesta)
                    conteo["sin_analisis" if vacio or not causa else "analizados"] += 1
                    sin_embedding = 0
                except Exception as e:  # noqa: BLE001
                    con.rollback()
                    conteo["errores"] += 1
                    sin_embedding += isinstance(e, EmbeddingError)
                    print(f"  [error] ticket {ticket}: {str(e)[:150]}", flush=True)
            print(f"  lote {k // LOTE + 1}: {conteo}", flush=True)
        return conteo
    finally:
        con.close()
