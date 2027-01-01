"""Sin marca.local.json el repo funciona; los datos propios salen de ese archivo."""
import importlib
import json

from config import marca


def test_lee_el_archivo_local(monkeypatch, tmp_path):
    ruta = tmp_path / "m.json"
    ruta.write_text(json.dumps({"productos": ["Producto Demo"]}), encoding="utf-8")
    monkeypatch.setenv("DELI_MARCA", str(ruta))
    assert importlib.reload(marca).PRODUCTOS == ("Producto Demo",)
    monkeypatch.setenv("DELI_MARCA", str(tmp_path / "no-existe.json"))
    assert importlib.reload(marca).PRODUCTOS == ()
    assert marca.FIRMA == "Saludos."
