"""Decisión de cierre de un ticket: embebe la causa, la compara contra los
patrones y deja `Diagnostico` (Modelo='cierre'), `Decision` y la arista
ticket→patrón.
"""
from __future__ import annotations

import hashlib
import json

from config.settings import EMBEDDING_DIMENSION, FOUNDRY_EMBEDDING_DEPLOYMENT
from etl.fuentes.foundry_embeddings import generar_embedding_foundry

MODELO_EMB = FOUNDRY_EMBEDDING_DEPLOYMENT or "text-embedding-3-small"
DIM = EMBEDDING_DIMENSION or 768
UMBRAL = 0.55          # similitud minima causa <-> patron para proponer patron
UMBRAL_ARISTA = 0.65   # similitud minima para crear la arista en el grafo


class EmbeddingError(RuntimeError):
    """Foundry no devolvió el embedding: el ticket queda sin decidir."""


def _huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _vector(causa: str) -> str | None:
    emb = generar_embedding_foundry(causa, MODELO_EMB, DIM)
    if not emb or len(emb) != DIM:
        return None
    return json.dumps([float(x) for x in emb], separators=(",", ":"))


def _mejor_patron(cur, literal: str) -> tuple[int | None, float]:
    cur.execute("""
        SELECT TOP 1 p.Id, 1 - VECTOR_DISTANCE('cosine', v.Vector,
                   CAST(CAST(? AS NVARCHAR(MAX)) AS VECTOR(768))) AS Sim
        FROM mundo.Vectorizacion v WITH (NOLOCK)
        JOIN resolucion.Patron p WITH (NOLOCK) ON p.Id = v.EntidadId
        WHERE v.EntidadTipo = 'patron' AND v.Modelo = ?
          AND p.Estado <> 'descartado'
        ORDER BY Sim DESC
    """, literal, MODELO_EMB)
    fila = cur.fetchone()
    return (int(fila[0]), float(fila[1])) if fila else (None, 0.0)


def decision_cierre(cur, ticket: int,
                    datos: dict) -> tuple[str, int | None, float]:
    """Crea el diagnóstico de cierre; devuelve (comentario, patron para arista, similitud)."""
    causa = (datos.get("causa") or "").strip()
    if not causa:
        return "sin causa en la conversacion", None, 0.0

    literal = _vector(causa)
    if not literal:
        # Sin decision: si se guardara 'revisar', el ticket no se reintentaria mas.
        raise EmbeddingError("sin embedding de la causa (revisar az login / cuota de Foundry)")

    confianza = datos.get("confianza")
    try:
        confianza = max(0.0, min(1.0, float(confianza)))
    except (TypeError, ValueError):
        confianza = 0.5

    mejor, sim_mejor = _mejor_patron(cur, literal)

    patron_final = mejor if (mejor and sim_mejor >= UMBRAL) else None
    accion_id = version_id = None
    if patron_final:
        cur.execute("""
            SELECT av.AccionId, p.AccionVersionId
            FROM resolucion.Patron p
            JOIN mundo.AccionVersion av ON av.Id = p.AccionVersionId
            WHERE p.Id = ?
        """, patron_final)
        fila = cur.fetchone()
        if fila:
            accion_id, version_id = int(fila[0]), int(fila[1])

    cur.execute("""
        INSERT INTO resolucion.Diagnostico
            (TicketId, AccionId, AccionVersionId, PatronId, Modelo, Resultado,
             AccionTexto, Confianza, Evidencia, CreadoEn)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, SYSUTCDATETIME())
    """, ticket, accion_id, version_id, patron_final, "cierre", causa,
         (datos.get("accion") or "").strip() or None,
         round(confianza, 2), _huella(causa + (datos.get("accion") or "")))

    detalle = f"causa IA: {causa}"
    if patron_final:
        detalle += f" | patron propuesto: {patron_final} ({sim_mejor:.2f})"
    arista = patron_final if (patron_final and sim_mejor >= UMBRAL_ARISTA) else None
    return detalle, arista, sim_mejor


def guardar_arista(cur, ticket: int, patron_id: int, confianza: float,
                   fuente: str) -> None:
    cur.execute("""
        SELECT 1 FROM mundo.Relacion WITH (NOLOCK)
        WHERE Tipo = 'ticket_patron' AND OrigenTipo = 'ticket' AND OrigenId = ?
          AND DestinoTipo = 'patron' AND DestinoId = ? AND Fuente = ?
    """, str(ticket), str(patron_id), fuente)
    if cur.fetchone():
        return
    cur.execute("""
        INSERT INTO mundo.Relacion
            (Tipo, OrigenTipo, OrigenId, DestinoTipo, DestinoId, Fuente,
             Confianza, VersionMinimaId, VersionMaximaId, Evidencia, FechaAlta)
        VALUES ('ticket_patron', 'ticket', ?, 'patron', ?, ?,
                ?, NULL, NULL, ?, SYSUTCDATETIME())
    """, str(ticket), str(patron_id), fuente, round(confianza, 2),
         f"revision ia: similitud {confianza:.3f}")


def guardar_decision(cur, diag_id: int, decision: str, comentario: str,
                     autor: str) -> None:
    cur.execute("""
        INSERT INTO resolucion.Decision
            (DiagnosticoId, Decision, Comentario, Autor, CreadoEn)
        VALUES (?, ?, ?, ?, SYSUTCDATETIME())
    """, diag_id, decision, (comentario or "")[:500], autor)
