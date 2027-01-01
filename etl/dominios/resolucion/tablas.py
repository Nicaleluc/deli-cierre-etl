"""Vincula cada ticket con las tablas que anoto el analisis (campo `objetos`).

Solo se vinculan tablas que existen en `mundo.Objeto`; la arista es la misma
`ticket_objeto` de Fuente 'cierre' y no se repite.
"""
from __future__ import annotations


def _limpio(nombre: str) -> str:
    return nombre.replace("[", "").replace("]", "").split(".")[-1].strip().lower()


def pares_ticket_tabla(datos: list[dict], filas_catalogo) -> tuple[set, set]:
    """(pares (ticket, objeto_id), nombres que no estan en el catalogo).

    `filas_catalogo`: (Id, Nombre, ProductoId, Esquema). Ante nombres repetidos
    gana el producto 1 y el esquema dbo.
    """
    catalogo: dict[str, tuple] = {}
    for oid, nombre, producto, esquema in filas_catalogo:
        orden = (producto != 1, (esquema or "dbo").lower() != "dbo", oid)
        clave = _limpio(nombre)
        if clave not in catalogo or orden < catalogo[clave]:
            catalogo[clave] = orden

    pares, sin_catalogo = set(), set()
    for dato in datos:
        objetos = dato.get("objetos")
        if not isinstance(objetos, list):
            continue
        for objeto in objetos:
            elegido = catalogo.get(_limpio(str(objeto)))
            if elegido:
                pares.add((str(int(dato["ticket"])), str(elegido[2])))
            else:
                sin_catalogo.add(str(objeto))
    return pares, sin_catalogo


def vincular_tablas(cur, datos: list[dict]) -> tuple[int, set]:
    """Crea las aristas que falten. Devuelve (creadas, nombres sin catalogo)."""
    if not any(dato.get("objetos") for dato in datos):
        return 0, set()
    cur.execute("SELECT Id, Nombre, ProductoId, Esquema FROM mundo.Objeto WHERE Tipo = 'tabla'")
    pares, sin_catalogo = pares_ticket_tabla(datos, cur.fetchall())
    creadas = 0
    for ticket, objeto in sorted(pares):
        cur.execute("""
            INSERT INTO mundo.Relacion
                (Tipo, OrigenTipo, OrigenId, DestinoTipo, DestinoId, Fuente,
                 Confianza, Evidencia, FechaAlta)
            SELECT 'ticket_objeto', 'ticket', ?, 'tabla', ?, 'cierre', 0.8,
                   'tabla citada en SQL del tecnico', SYSUTCDATETIME()
            WHERE NOT EXISTS (
                SELECT 1 FROM mundo.Relacion
                WHERE Tipo = 'ticket_objeto' AND OrigenTipo = 'ticket' AND OrigenId = ?
                  AND DestinoTipo = 'tabla' AND DestinoId = ?)
        """, ticket, objeto, ticket, objeto)
        creadas += max(cur.rowcount, 0)
    return creadas, sin_catalogo
