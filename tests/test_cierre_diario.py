from etl.dominios.cierre import diario
from etl.dominios.cierre.diario import sin_analisis
from etl.luna import modelo

CON_TECNICO = {"tiene_tecnico": True}


def test_no_se_analizan_llamadas_fusionados_ni_sin_respuesta():
    assert sin_analisis(1, "Llamada perdida de X", CON_TECNICO, [])
    assert sin_analisis(1, "Consulta", CON_TECNICO, [(1, 2)])
    assert sin_analisis(1, "Consulta", {"tiene_tecnico": False}, [])
    # El que recibe la fusión sí se analiza.
    assert not sin_analisis(1, "Consulta", CON_TECNICO, [(2, 1)])


def test_interpretar_descarta_lo_ilegible():
    respuesta = {"output": [{"type": "reasoning"}, {"type": "message", "content": [
        {"text": '```\n{"ticket": 5, "causa": "a"},\nbasura\n{"causa": "sin ticket"}\n```'}]}]}
    assert modelo.interpretar(respuesta) == {5: {"ticket": 5, "causa": "a"}}


def test_las_reglas_salen_del_archivo():
    texto = modelo.reglas()
    assert "Formato de salida" in texto and "Modo B" not in texto


def test_sin_conversaciones_se_confirma_en_freshdesk(monkeypatch):
    respuesta = []
    monkeypatch.setattr(diario.freshdesk, "tiene_conversaciones", lambda t: respuesta[-1])
    for valor in (False, True, None):
        respuesta.append(valor)
        assert diario.falta_descarga(1, "Consulta", []) is valor
    # Con conversaciones o llamada perdida no se consulta.
    assert diario.falta_descarga(1, "Consulta", [{"texto": "x"}]) is False
    assert diario.falta_descarga(1, "Llamada perdida de X", []) is False


def test_con_descarga_pendiente_no_se_toma():
    class Cursor:
        def execute(self, sql, *params):
            assert sql.count("?") == len(params)
            self.filas = [(2,)] if "TicketPendiente p" in sql else [(1, "a"), (2, "b")]

        def fetchall(self):
            return self.filas

    assert diario._pendientes(Cursor(), 10) == [(1, "a")]


def test_solo_se_sugiere_de_soluciones_claras_sin_articulo():
    dato = {"accion": "a", "resuelto": None, "confianza": 0.9,
            "articulo_sugerido": {"titulo": " T ", "resumen": "R"}}
    assert diario.sugerencia(dato, []) == ("T", "R")
    assert diario.sugerencia(dato, [7]) is None
    for cambio in ({"accion": None}, {"resuelto": "no"}, {"confianza": 0.7},
                   {"articulo_sugerido": None}, {"articulo_sugerido": {"titulo": "T"}}):
        assert diario.sugerencia({**dato, **cambio}, []) is None
