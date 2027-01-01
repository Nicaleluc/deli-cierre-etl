"""Un fallo de embedding no debe dejar el ticket decidido."""
from __future__ import annotations

import json
import sys

import pytest

from cli import cargar_cierre_chat as cargador
from etl.dominios.resolucion import decisiones


class CursorFalso:
    """Anota el SQL ejecutado."""

    def __init__(self):
        self.sql: list[str] = []

    def execute(self, sql, *params):
        self.sql.append(sql)

    def fetchone(self):
        return (1, None)


class ConexionFalsa:
    def __init__(self):
        self.cur = CursorFalso()

    def cursor(self):
        return self.cur

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def test_sin_embedding_no_decide(monkeypatch):
    monkeypatch.setattr(decisiones, "generar_embedding_foundry", lambda *a: None)
    cur = CursorFalso()
    with pytest.raises(decisiones.EmbeddingError):
        decisiones.decision_cierre(cur, 10, {"causa": "no factura"})
    assert cur.sql == []


def test_el_cargador_corta_sin_guardar_decisiones(monkeypatch, tmp_path, capsys):
    archivo = tmp_path / "diagnosticos_99.jsonl"
    archivo.write_text(
        "\n".join(json.dumps({"ticket": n, "causa": "x"}) for n in range(1, 11)),
        encoding="utf-8")
    con = ConexionFalsa()
    monkeypatch.setattr(cargador, "_ya_tiene_decision", lambda cur, t: False)
    monkeypatch.setattr(cargador, "get_connection", lambda: con)
    monkeypatch.setattr(cargador.time, "sleep", lambda s: None)
    monkeypatch.setattr(decisiones, "generar_embedding_foundry", lambda *a: None)
    monkeypatch.setattr(sys, "argv",
                        ["x", "--archivo", str(archivo), "--aplicar"])

    cargador.main()

    salida = capsys.readouterr().out
    assert "'error': 3" in salida and "'nuevo': 0" in salida
    assert "CORTE" in salida
    assert not any("INSERT" in s for s in con.cur.sql)
