"""Tipo de gestión: validación de la fila y guardado en la clasificación."""
import importlib.util
from pathlib import Path

from etl.analisis import cierre
from etl.analisis.gestion import normalizar
from etl.analisis import clasificacion
from etl.dominios.resolucion.clasificacion import guardar_clasificacion

_RUTA = Path(__file__).parents[1] / "scripts/tandas.py"
_SPEC = importlib.util.spec_from_file_location("tandas_cierre", _RUTA)
herramientas = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(herramientas)


class Cursor:
    def __init__(self):
        self.llamadas = []

    def execute(self, sql, *params):
        self.llamadas.append((sql, params))

    def fetchone(self):
        return (1,)


def test_normalizar_gestion():
    assert normalizar("tecnico") == "Técnico"
    assert normalizar(" Usuario ") == "Usuario"
    assert normalizar("Sin dato") is None
    assert normalizar(None) is None


def test_sin_datos_no_toca_la_base():
    cur = Cursor()
    assert guardar_clasificacion(cur, 1, {"causa": "c"}, fuente="cierre") == []
    assert cur.llamadas == []


def test_guarda_solo_lo_que_viene():
    cur = Cursor()
    guardadas = guardar_clasificacion(
        cur, 10, {"gestion": "Técnico", "subcategoria": "precios"}, fuente="cierre")
    assert guardadas == ["CategoriaId", "SubcategoriaId", "TipoResponsableId"]
    sql, params = cur.llamadas[-1]
    assert params == (10, 1, 1, 1, "cierre", 1, 1, 1, "cierre")
    assert "Modalidad" not in sql and "MotivoId" not in sql
    assert cur.llamadas[0][1] == ("Artículo / Stock / Inventario",)


def test_producto_crea_la_arista_solo_si_el_tipo_existe(monkeypatch):
    monkeypatch.setattr(clasificacion, "PRODUCTOS", ("Producto Demo",))
    cur = Cursor()
    guardar_clasificacion(cur, 10, {"producto": "Producto Demo", "confianza": 0.8}, fuente="cierre")
    sql, params = cur.llamadas[-1]
    assert "grafo.AristaTipoValido" in sql
    assert params == ("10", "1", "cierre", 0.8, "10", "cierre")


def test_categoria_sale_de_la_subcategoria():
    fila = clasificacion.normalizar({"categoria": "Sistema", "subcategoria": "Cheques"})
    assert fila["categoria"] == "Caja y tesorería"
    assert clasificacion.normalizar({"motivo": "otro"})["motivo"] is None


def test_las_reglas_nombran_todas_las_subcategorias():
    reglas = (_RUTA.parents[1] / "etl/luna/reglas.template.txt").read_text(encoding="utf-8")
    for subs in clasificacion.CATEGORIAS.values():
        for sub in subs:
            assert f"`{sub}`" in reglas


def test_fila_acepta_gestion_opcional():
    fila = {"ticket": 1, "causa": "c", "accion": "a", "modalidad": None,
            "resuelto": None, "confianza": 0.5}
    assert herramientas.valida(fila)
    assert herramientas.valida({**fila, "gestion": "Usuario"})
    assert not herramientas.valida({**fila, "gestion": "Cliente"})
    assert herramientas.valida({**fila, "prioridad": "Alta", "subcategoria": "Vales"})
    assert not herramientas.valida({**fila, "subcategoria": "inventada"})


def test_modo_local_devuelve_gestion():
    compacto = {"ticket": 1, "tiene_tecnico": True, "solo_fusion": False,
                "cliente_despues": True, "exito_tecnico": False}
    fila, _ = cierre.normalizar(
        {"causa": "c", "accion": "a", "gestion": "tecnico", "confianza": 0.9}, compacto)
    assert fila["gestion"] == "Técnico"
