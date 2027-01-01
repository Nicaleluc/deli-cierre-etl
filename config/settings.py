"""Configuración de deli-cierre-etl.

SQL Server, Foundry (embeddings de la causa) y Ollama (análisis
local opcional). Credenciales en `.env` (raíz del repo); si no existe, se
heredan del `.env` del runtime `deli` (`../.env`) para no duplicar secrets.
No importar `.env` directo: usar `config.settings`.
"""
import os
from pathlib import Path

from config import marca

_BASE_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BASE_DIR / ".env"
_ENV_RUNTIME = _BASE_DIR.parent / ".env"


def _cargar_env(ruta: Path) -> None:
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        clave = clave.strip()
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        os.environ.setdefault(clave, valor)


# El .env del repo pisa; lo que falte se completa con el del runtime.
_cargar_env(_ENV_FILE)
_cargar_env(_ENV_RUNTIME)


def _get(clave: str, default: str = "") -> str:
    return os.getenv(clave, default)


# SQL SERVER
SQL_SERVER = _get("SQL_SERVER")
SQL_DATABASE = _get("SQL_DATABASE")
SQL_USERNAME = _get("SQL_USERNAME")
SQL_PASSWORD = _get("SQL_PASSWORD")
SQL_DRIVER = _get("SQL_DRIVER", "ODBC Driver 18 for SQL Server")

# OLLAMA (análisis local de tickets de cierre, modo B)
OLLAMA_BASE_URL = _get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_LLM_MODEL = _get("OLLAMA_LLM_MODEL", "qwen2.5:7b-instruct-q4_K_M")
OLLAMA_TIMEOUT = int(_get("OLLAMA_TIMEOUT", "120"))

# FOUNDRY / AZURE OPENAI - embeddings de la causa (768)
FOUNDRY_ENDPOINT = _get("FOUNDRY_ENDPOINT") or marca.FOUNDRY_ENDPOINT
FOUNDRY_EMBEDDING_DEPLOYMENT = _get(
    "FOUNDRY_EMBEDDING_DEPLOYMENT", "text-embedding-3-small"
)
FOUNDRY_API_VERSION = _get("FOUNDRY_API_VERSION", "2024-10-21")
EMBEDDING_DIMENSION = int(_get("EMBEDDING_DIMENSION", "768"))
AZURE_CLIENT_ID = _get("AZURE_CLIENT_ID")

# Carpeta con entrada/, partes/ y diagnosticos_<ronda>.jsonl (circuito de análisis).
CIERRE_DIR = Path(
    _get("CIERRE_DIR")
    or _get("DELI_CLOUDE_DIR")
    or str(_BASE_DIR / "temp" / "Cloude")
)
