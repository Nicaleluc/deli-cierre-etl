from etl.dominios.resolucion.tablas import pares_ticket_tabla, vincular_tablas

CATALOGO = [(10, "MovimientosDemo", 1, "dbo"), (20, "Empresas", 2, "x"), (30, "Empresas", 1, "dbo")]


def test_empareja_sin_esquema_y_descarta_lo_no_catalogado():
    datos = [{"ticket": 5, "objetos": ["dbo.[MovimientosDemo]", "movimientosdemo", "dbo.Inventada"]},
             {"ticket": 6, "objetos": None}]
    pares, sin = pares_ticket_tabla(datos, CATALOGO)
    assert pares == {("5", "10")}
    assert sin == {"dbo.Inventada"}


def test_nombre_repetido_prefiere_producto_uno_y_dbo():
    pares, _ = pares_ticket_tabla([{"ticket": 7, "objetos": ["Empresas"]}], CATALOGO)
    assert pares == {("7", "30")}


def test_sin_objetos_no_consulta_la_base():
    assert vincular_tablas(None, [{"ticket": 1}]) == (0, set())
