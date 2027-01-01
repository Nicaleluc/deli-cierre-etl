"""Compactado y validación del análisis de cierre. Sin base ni red."""
from etl.analisis import cierre
from etl.analisis import modalidad

LARGO = ("Se reviso la configuracion del puesto y se reinicio el servicio de "
         "facturacion; quedo operativo el envio de comprobantes.")


def _compacto(**over):
    base = {
        "ticket": 123,
        "texto": "ASUNTO: x\nDESCRIPCION: y\nTEC: z",
        "tiene_tecnico": True,
        "solo_fusion": False,
        "cliente_despues": False,
        "exito_tecnico": False,
        "n_tecnicos": 1,
    }
    base.update(over)
    return base


def test_limpiar_saca_citas_firmas_y_redacta():
    texto = ("> mensaje citado\n"
             "Hola, se reinicio el servicio. Llamar al 1145678901.\n"
             "Acceso TeamViewer 123456789\n"
             "Escribir a soporte@example.com\n"
             "Saludos")
    limpio = cierre.limpiar(texto, 500)
    assert "mensaje citado" not in limpio
    assert "Saludos" not in limpio
    assert "[tel]" in limpio
    assert "[acceso-remoto]" in limpio
    assert "[mail]" in limpio
    assert "1145678901" not in limpio


def test_limpiar_recorta_al_tope():
    assert len(cierre.limpiar("a" * 500, 50)) == 50


def test_respuesta_larga_del_tecnico_conserva_el_final():
    texto = "Se probó en una copia. " + "detalle " * 400 + "En resumen, cambiar la condición de venta."
    compacto = cierre.compactar(7, "Asunto", "Descripcion", [
        {"de_cliente": False, "nota_privada": False, "texto": texto}])
    enviado = compacto["tecnicos"][0]["texto"]
    assert len(enviado) <= cierre.MAX_TECNICO
    assert enviado.startswith("Se probó en una copia.")
    assert enviado.endswith("cambiar la condición de venta.")


def test_compactar_detecta_confirmacion_del_cliente():
    conversaciones = [
        {"de_cliente": False, "nota_privada": False, "texto": LARGO},
        {"de_cliente": True, "nota_privada": False, "texto": "Quedo andando, gracias."},
    ]
    compacto = cierre.compactar(7, "Asunto", "Descripcion", conversaciones)
    assert compacto["tiene_tecnico"] is True
    assert compacto["cliente_despues"] is True
    assert compacto["solo_fusion"] is False
    assert "CLI: Quedo andando" in compacto["texto"]


def test_compactar_sin_cliente_despues():
    conversaciones = [
        {"de_cliente": True, "nota_privada": False, "texto": "No funciona el cierre."},
        {"de_cliente": False, "nota_privada": False, "texto": LARGO},
    ]
    compacto = cierre.compactar(7, "Asunto", "Descripcion", conversaciones)
    assert compacto["cliente_despues"] is False


def test_compactar_solo_fusion_no_es_contenido():
    conversaciones = [
        {"de_cliente": False, "nota_privada": True, "texto": "Ticket fusionado con 999."},
    ]
    compacto = cierre.compactar(7, "Asunto", "", conversaciones)
    assert compacto["solo_fusion"] is True
    assert compacto["tiene_tecnico"] is False
    fila, motivo = cierre.normalizar({"causa": "x", "accion": "y",
                                      "resuelto": "si", "confianza": 0.9}, compacto)
    assert fila == cierre.fila_vacia(7)
    assert motivo is None


def test_normalizar_baja_el_si_sin_confirmacion():
    fila, motivo = cierre.normalizar(
        {"causa": "Servicio caido", "accion": "Se reinicio el servicio",
         "resuelto": "si", "confianza": 0.9},
        _compacto())
    assert fila["resuelto"] is None
    assert fila["confianza"] <= 0.65
    assert motivo is None


def test_normalizar_acepta_confirmacion_o_exito():
    fila, _ = cierre.normalizar(
        {"causa": "Servicio caido", "accion": "Se reinicio", "resuelto": "si",
         "confianza": 0.9},
        _compacto(cliente_despues=True))
    assert fila["resuelto"] == "si"

    fila, _ = cierre.normalizar(
        {"causa": "Servicio caido", "accion": "Se reinicio", "resuelto": "sí",
         "confianza": 0.9},
        _compacto(exito_tecnico=True))
    assert fila["resuelto"] == "si"


def test_normalizar_marca_dudosos():
    fila, motivo = cierre.normalizar(None, _compacto())
    assert fila["confianza"] == 0.0
    assert motivo == "modelo_sin_json"

    fila, motivo = cierre.normalizar(
        {"causa": "Servicio caido", "accion": "Se reinicio", "resuelto": None,
         "confianza": 0.3},
        _compacto())
    assert motivo == "baja_confianza"
    assert fila["confianza"] == 0.3


def test_normalizar_recorta_y_redacta():
    fila, _ = cierre.normalizar(
        {"causa": "Causa " * 100, "accion": "Llamar al 1145678901",
         "resuelto": "no", "confianza": 2},
        _compacto())
    assert len(fila["causa"]) <= 180
    assert fila["confianza"] == 1.0
    assert "[tel]" in fila["accion"]
    assert fila["resuelto"] == "no"


def test_limpiar_conserva_contenido_tras_el_saludo():
    assert cierre.limpiar("Buen día, se reinició el servicio.", 200) == "se reinició el servicio."
    assert cierre.limpiar("Buenos días!\nSe cambió la IP.", 200) == "Se cambió la IP."
    assert cierre.limpiar("Hola, ya se ve la transferencia.", 200) == "ya se ve la transferencia."


def test_limpiar_corta_la_cita():
    assert cierre.limpiar("Ok gracias Enviado el: jueves 25, bla", 200) == "Ok gracias"
    assert cierre.limpiar("Quedó andando. El mar, 23 jun 2026, X escribió: bla", 200) == \
        "Quedó andando."


def test_limpiar_redacta_acceso_alfanumerico():
    assert "[acceso-remoto]" in cierre.limpiar("TeamViewer: demo1234 Motivo: x", 200)
    assert "[acceso-remoto]" in cierre.limpiar("ID TeamViewer: abc123 PASS TeamViewer: xyz9", 200)


def test_limpiar_redacta_claves_y_reenvios():
    assert "[clave]" in cierre.limpiar("CONTRASEÑA ClaveDemo1", 200)
    assert "[clave]" in cierre.limpiar("clave: abc123", 200)
    limpio = cierre.limpiar("texto ----- Mensaje reenviado ----- mas", 200)
    assert "Mensaje reenviado" not in limpio
    assert limpio == "texto mas"


def test_parsear_json_tolera_markdown():
    assert cierre.parsear_json('```json\n{"causa": "x"}\n```') == {"causa": "x"}
    assert cierre.parsear_json("texto antes {\"causa\": \"x\"} texto despues") == {"causa": "x"}
    assert cierre.parsear_json("sin json") is None


def test_fila_entrada_estructurada():
    conversaciones = [
        {"de_cliente": False, "nota_privada": True, "texto": LARGO},
        {"de_cliente": True, "nota_privada": False, "texto": "Gracias, quedo andando."},
    ]
    fila = cierre.fila_entrada(cierre.compactar(7, "Asunto", "Descripcion", conversaciones))
    assert set(fila) == {"ticket", "asunto", "descripcion", "tecnico", "cliente", "senales"}
    assert fila["ticket"] == 7
    assert fila["asunto"] == "Asunto"
    assert fila["tecnico"][0]["nota_privada"] is True
    assert fila["cliente"] == "Gracias, quedo andando."
    assert fila["senales"] == {
        "tiene_tecnico": True,
        "solo_fusion": False,
        "cliente_despues": True,
        "exito_tecnico": False,
    }


def test_normalizar_modalidad_acepta_codigos_y_alias():
    assert modalidad.normalizar("respuesta") == "respuesta"
    assert modalidad.normalizar("Base de datos") == "base_datos"
    assert modalidad.normalizar("coordinación con el cliente") == "coordinacion"
    assert modalidad.normalizar("otra cosa") is None
    assert modalidad.normalizar(None) is None


def test_normalizar_cierre_devuelve_modalidad():
    fila, _ = cierre.normalizar(
        {"causa": "No encontraba el listado", "accion": "Se indicó la ruta",
         "modalidad": "respuesta", "resuelto": "si", "confianza": 0.9},
        _compacto(cliente_despues=True))
    assert fila["modalidad"] == "respuesta"


def test_clasificar_por_texto_tres_tipos():
    respuesta, conf_r = modalidad.clasificar_por_texto(
        "Cliente no encontraba el listado",
        "Se indicó la ruta Menú > Tesorería > Listados")
    assert respuesta == "respuesta"
    assert 0 < conf_r <= 0.85

    base, _ = modalidad.clasificar_por_texto(
        "Ticket faltante en caja de tesorería",
        "Se insertó el registro en la tabla por SQL")
    assert base == "base_datos"

    coord, _ = modalidad.clasificar_por_texto(
        "Solicita capacitación", "Se coordinó capacitación con el cliente")
    assert coord == "coordinacion"

    assert modalidad.clasificar_por_texto("sin datos", "se atendió por teléfono") == (None, 0.0)
    assert modalidad.clasificar_por_texto(None, None) == (None, 0.0)
