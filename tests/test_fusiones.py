from etl.dominios.resolucion.fusiones import pares_fusion


def test_un_solo_par_aunque_lo_anoten_los_dos():
    datos = [{"ticket": 1, "fusionado_con": [2, "#3"]}, {"ticket": 2, "fusionado_con": [1]}]
    assert pares_fusion(datos) == {(1, 2), (1, 3)}


def test_descarta_vacios_propios_y_no_numericos():
    datos = [{"ticket": 5, "fusionado_con": [5, "abc"]}, {"ticket": 6, "fusionado_con": None}]
    assert pares_fusion(datos) == set()
