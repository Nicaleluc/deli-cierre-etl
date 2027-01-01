"""La recolección queda acotada a los ids del mes."""
from datetime import date

from etl.analisis import cierre


class _Cursor:
    def __init__(self, fila):
        self.fila = fila

    def execute(self, sql, parametros):
        self.parametros = parametros

    def fetchone(self):
        return self.fila


def test_un_parametro_por_marca_con_y_sin_desde():
    for sql, desde in ((cierre.SQL_IDS, None),
                       (cierre.SQL_IDS_DESDE, 500)):
        valores = cierre.parametros_ids(
            35, desde, date(2026, 11, 1), date(2026, 12, 1), piso=100)
        assert sql.count("?") == len(valores)


def test_el_piso_va_despues_de_las_fechas():
    valores = cierre.parametros_ids(
        35, 500, date(2026, 11, 1), date(2026, 12, 1), piso=100)
    assert valores[valores.index(date(2026, 12, 1)) + 1] == 100
    assert valores[-1] == 500


def test_rango_del_mes():
    inicio, fin = date(2026, 11, 1), date(2026, 12, 1)
    assert cierre.rango_ids_mes(_Cursor((10, 90)), inicio, fin) == (10, 90)
    assert cierre.rango_ids_mes(_Cursor((None, None)), inicio, fin) is None
