"""Los tests usan las plantillas, no la configuración local."""
import os
from pathlib import Path

os.environ["DELI_CATALOGO"] = str(
    Path(__file__).resolve().parents[1] / "config" / "catalogo.template.json")
