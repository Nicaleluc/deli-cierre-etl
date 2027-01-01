"""Embeddings con Foundry / Azure OpenAI (`text-embedding-3-small`).

Auth: Entra ID. En local usa `az login`; en Azure, la Managed Identity
indicada en `AZURE_CLIENT_ID`.
"""

import logging
import os

logger = logging.getLogger(__name__)

_MODELO_DEFAULT = "text-embedding-3-small"
_DIM_DEFAULT = 768
_API_VERSION_DEFAULT = "2024-10-21"
_SCOPE = "https://cognitiveservices.azure.com/.default"

_client = None


def _get_client():
    global _client
    if _client is not None:
        return _client

    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    from openai import AzureOpenAI

    from config import settings

    endpoint = (settings.FOUNDRY_ENDPOINT or "").strip()
    if not endpoint:
        raise RuntimeError(
            "FOUNDRY_ENDPOINT no configurado. "
            "Ej: https://<recurso>.openai.azure.com/"
        )

    client_id = (settings.AZURE_CLIENT_ID or "").strip() or None
    kwargs = {}
    if client_id:
        kwargs["managed_identity_client_id"] = client_id
    credential = DefaultAzureCredential(**kwargs)
    token_provider = get_bearer_token_provider(credential, _SCOPE)

    _client = AzureOpenAI(
        azure_endpoint=endpoint,
        azure_ad_token_provider=token_provider,
        api_version=settings.FOUNDRY_API_VERSION or _API_VERSION_DEFAULT,
    )
    return _client


def generar_embedding_foundry(texto: str, modelo: str = None, dimension: int = None):
    """Devuelve el embedding (list[float]) o None si falla."""
    if not texto or not texto.strip():
        return None

    from config import settings

    modelo = modelo or settings.FOUNDRY_EMBEDDING_DEPLOYMENT or _MODELO_DEFAULT
    dimension = dimension or settings.EMBEDDING_DIMENSION or _DIM_DEFAULT

    try:
        resp = _get_client().embeddings.create(
            model=modelo,
            input=texto[:8000],
            dimensions=dimension,
        )
        return list(resp.data[0].embedding)
    except Exception as e:
        logger.error("Foundry embedding fallo: %s", e)
        return None
