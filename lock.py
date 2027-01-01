"""Lock de aplicación en SQL Server para evitar corridas solapadas."""

import logging
import os

import pyodbc


def _conn_str() -> str:
    pwd = (os.getenv("SQL_PASSWORD") or "").replace("}", "}}")
    return (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={os.getenv('SQL_SERVER', '')};"
        f"DATABASE={os.getenv('SQL_DATABASE', '')};"
        f"UID={os.getenv('SQL_USERNAME', '')};"
        f"PWD={{{pwd}}};"
        "TrustServerCertificate=no;"
    )


def with_lock(recurso: str, fn) -> None:
    """Ejecuta fn solo si se obtiene el lock; si está ocupado, omite."""
    cn = pyodbc.connect(_conn_str(), autocommit=True, timeout=30)
    cur = cn.cursor()
    try:
        cur.execute(
            "SET NOCOUNT ON; DECLARE @r INT; "
            "EXEC @r = sp_getapplock @Resource = ?, @LockMode = 'Exclusive', "
            "@LockOwner = 'Session', @LockTimeout = 0; SELECT @r;",
            recurso,
        )
        fila = cur.fetchone()
        rc = fila[0] if fila else None
        if rc is None or rc < 0:
            logging.warning("Lock %s ocupado; se omite esta corrida.", recurso)
            return
        fn()
    finally:
        try:
            cur.execute(
                "SET NOCOUNT ON; EXEC sp_releaseapplock @Resource = ?, "
                "@LockOwner = 'Session';",
                recurso,
            )
        except Exception:
            pass
        cn.close()
