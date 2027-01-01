from etl.dominios.cierre import enlaces


def test_fusion_este_ticket_se_fusiona_con_otro():
    notas = ["Este ticket se cerrará y se fusionará con el ticket 9000005"]
    assert enlaces.fusiones(9000004, notas) == [(9000004, 9000005)]


def test_fusion_otros_apuntan_a_este():
    notas = ["Los tickets con los ID 9000003 y 9000002 se fusionarán con este ticket."]
    assert enlaces.fusiones(9000001, notas) == [(9000002, 9000001), (9000003, 9000001)]


def test_combinado_y_sin_autoenlace():
    assert enlaces.fusiones(10000, ["Combinado con el ticket 10000"]) == []
    assert enlaces.fusiones(20000, ["Combinado con el ticket 30000 Descripción: x"]) == [
        (30000, 20000)]


def test_objetos_solo_tablas_conocidas():
    conocidas = {"valoresdemo": "1665", "pagosdemo": "10"}
    sql = ["select * from valoresdemo where numero=1 update ValoresDemo set x=1",
           "select * from dbo.PagosDemo r join noexiste n on 1=1"]
    assert enlaces.objetos_desde_sql(sql, conocidas) == ["1665", "10"]


def test_objetos_sin_sql_no_devuelve_nada():
    assert enlaces.objetos_desde_sql(["se corrigió el importe"], {"x": "1"}) == []


def test_conocimiento_descarta_inexistentes():
    assert enlaces.ids_conocimiento([5, 7, 5, "a", True], {5}) == [5]
    assert enlaces.ids_conocimiento(None, {5}) == []
