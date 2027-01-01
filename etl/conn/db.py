"""Conexión SQL de escritura (el cargador crea relaciones y aristas)."""
from __future__ import annotations

import pyodbc

from config.settings import (
    SQL_DATABASE,
    SQL_DRIVER,
    SQL_PASSWORD,
    SQL_SERVER,
    SQL_USERNAME,
)


def _validar() -> None:
    faltan = [n for n, v in (
        ("SQL_SERVER", SQL_SERVER), ("SQL_DATABASE", SQL_DATABASE),
        ("SQL_USERNAME", SQL_USERNAME), ("SQL_PASSWORD", SQL_PASSWORD),
    ) if not v]
    if faltan:
        raise RuntimeError(
            "Faltan variables SQL en .env: " + ", ".join(faltan)
            + " (copiar .env.template a .env y completar)")


def _conn_str() -> str:
    _validar()
    pwd = "{" + SQL_PASSWORD.replace("}", "}}") + "}"
    return (
        f"DRIVER={{{SQL_DRIVER}}};SERVER={SQL_SERVER};DATABASE={SQL_DATABASE};"
        f"UID={SQL_USERNAME};PWD={pwd};TrustServerCertificate=no;"
    )


def get_connection() -> pyodbc.Connection:
    return pyodbc.connect(_conn_str(), timeout=30)
