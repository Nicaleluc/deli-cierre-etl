"""Análisis de tickets de cierre: compactado por código y redacción con Ollama.

Circuito:

    consulta pyodbc -> compactado -> señales deterministas -> Ollama -> validación

Solo lectura: todas las consultas de este módulo son SELECT.

El compactado descarta citas, firmas y avisos, y deja asunto + descripción +
las últimas respuestas del técnico + el último mensaje del cliente. Con eso el
modelo recibe ~1/3 del texto original y con mejor señal.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from config import marca
from config.settings import CIERRE_DIR, OLLAMA_BASE_URL, OLLAMA_LLM_MODEL, OLLAMA_TIMEOUT
from etl.analisis import clasificacion
from etl.analisis.gestion import normalizar as normalizar_gestion
from etl.analisis.modalidad import normalizar as normalizar_modalidad

# --------------------------------------------------------------------------
# Carpeta del circuito (temp/Cloude y sus carpetas por mes: 2026-11, 2026-10, ...)
# --------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[2]          # deli-cierre-etl/
_RX_MES = re.compile(r"^\d{4}-\d{2}$")


def carpeta_cloude(valor: str | Path | None = None) -> Path:
    """Carpeta base del circuito Cloude.

    Orden: valor recibido (--dir), variable DELI_CLOUDE_DIR, CIERRE_DIR del
    `.env`, o deli-cierre-etl/temp/Cloude.
    """
    if valor:
        return Path(valor).expanduser().resolve()
    env = (os.environ.get("DELI_CLOUDE_DIR") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if CIERRE_DIR:
        return Path(CIERRE_DIR).expanduser().resolve()
    return REPO / "temp" / "Cloude"


def mes_de_carpeta(carpeta: str | Path) -> str | None:
    """`YYYY-MM` si la carpeta se llama como un mes; si no, None."""
    nombre = Path(carpeta).name
    return nombre if _RX_MES.match(nombre) else None


def rango_mes(mes: str) -> tuple[date, date]:
    """(primer día del mes, primer día del mes siguiente) para FechaCreacion."""
    if not _RX_MES.match(mes or ""):
        raise ValueError(f"mes inválido: {mes!r} (usar YYYY-MM)")
    anio, numero = int(mes[:4]), int(mes[5:7])
    if not 1 <= numero <= 12:
        raise ValueError(f"mes inválido: {mes!r} (usar YYYY-MM)")
    inicio = date(anio, numero, 1)
    fin = date(anio + 1, 1, 1) if numero == 12 else date(anio, numero + 1, 1)
    return inicio, fin


# --------------------------------------------------------------------------
# Consultas (solo lectura, todo parametrizado)
# --------------------------------------------------------------------------
ESTADOS_CERRADOS = (4, 5)
ASUNTO_EXCLUIDO = "%Llamada perdida%"
MARCA_FUSION = "%fusionado%"
MIN_TECNICO = 80

SQL_TICKETS = (
    "SELECT Id, Asunto, CAST(Descripcion AS NVARCHAR(MAX)) "
    "FROM freshdesk.Ticket WITH (NOLOCK) WHERE Id IN ("
)
SQL_CONVERSACIONES = (
    "SELECT TicketId, EsEntrante, EsPrivada, CAST(Cuerpo AS NVARCHAR(MAX)) "
    "FROM freshdesk.Conversacion WITH (NOLOCK) WHERE TicketId IN ("
)


def marcadores(cantidad: int) -> str:
    """Marcadores de una lista IN. Los valores van siempre por parámetro."""
    return ", ".join(["?"] * cantidad)


# Cerrados del mes (FechaCreacion) que no tienen ningún diagnóstico previo.
_SQL_IDS_BASE = """
SELECT TOP (?) t.Id
FROM freshdesk.Ticket t WITH (NOLOCK)
WHERE t.EstadoId IN (?, ?)
  AND t.Asunto NOT LIKE ?
  AND t.FechaCreacion >= ? AND t.FechaCreacion < ?
  AND t.Id >= ?
  AND NOT EXISTS (SELECT 1 FROM resolucion.Diagnostico d WITH (NOLOCK)
                  WHERE d.TicketId = t.Id)
  AND EXISTS (SELECT 1 FROM freshdesk.Conversacion c WITH (NOLOCK)
              WHERE c.TicketId = t.Id AND c.EsEntrante = ?
                AND LEN(CAST(c.Cuerpo AS NVARCHAR(MAX))) > ?
                AND CAST(c.Cuerpo AS NVARCHAR(MAX)) NOT LIKE ?)
"""
SQL_IDS = _SQL_IDS_BASE + "ORDER BY t.Id DESC"
SQL_IDS_DESDE = _SQL_IDS_BASE + "  AND t.Id < ?\nORDER BY t.Id DESC"

_SQL_CONTAR_BASE = """
SELECT COUNT_BIG(DISTINCT t.Id)
FROM freshdesk.Ticket t WITH (NOLOCK)
WHERE t.EstadoId IN (?, ?)
  AND t.FechaCreacion >= ? AND t.FechaCreacion < ?
  AND NOT EXISTS (SELECT 1 FROM resolucion.Diagnostico d WITH (NOLOCK)
                  WHERE d.TicketId = t.Id)
"""
SQL_CONTAR = _SQL_CONTAR_BASE
SQL_CONTAR_DESDE = _SQL_CONTAR_BASE + "  AND t.Id < ?\n"



# El índice va forzado (lo crea el SQL de deli-freshdesk-etl): con las
# fechas como parámetros SQL prefería recorrer la tabla entera, más de 10 minutos.
SQL_RANGO_IDS_MES = """
SELECT MIN(t.Id), MAX(t.Id)
FROM freshdesk.Ticket t WITH (NOLOCK, INDEX(IX_freshdesk_Ticket_FechaCreacion))
WHERE t.FechaCreacion >= ? AND t.FechaCreacion < ?
"""


def rango_ids_mes(cur, inicio: date, fin: date) -> tuple[int, int] | None:
    """(primer id, último id) de los tickets del mes, o None si no hay ninguno.

    Acota la recolección: sin piso, cuando quedan menos tickets que los pedidos
    la consulta recorre toda la tabla hasta el ticket más viejo.
    """
    cur.execute(SQL_RANGO_IDS_MES, (inicio, fin))
    fila = cur.fetchone()
    if not fila or fila[0] is None:
        return None
    return int(fila[0]), int(fila[1])


def parametros_ids(limite: int, desde: int | None,
                              inicio: date, fin: date, piso: int = 0) -> list:
    """Parámetros del SELECT de ids (mes por FechaCreacion)."""
    valores = [
        limite,
        *ESTADOS_CERRADOS,
        ASUNTO_EXCLUIDO,
        inicio, fin,
        piso,
        0,
        MIN_TECNICO,
        MARCA_FUSION,
    ]
    if desde is not None:
        valores.append(desde)
    return valores


def parametros_conteo(inicio: date, fin: date,
                                 desde: int | None = None) -> list:
    """Parámetros del conteo de pendientes."""
    valores = [*ESTADOS_CERRADOS, inicio, fin]
    if desde is not None:
        valores.append(desde)
    return valores


# --------------------------------------------------------------------------
# Compactado
# --------------------------------------------------------------------------
MAX_ASUNTO = 100
MAX_DESCRIPCION = 220
MAX_TECNICO = 1500
MAX_CLIENTE = 250
MAX_TEXTO = 5500

_RE_HTML = re.compile(r"<[^>]{1,200}>")
_RE_ESPACIOS = re.compile(r"\s+")
_RE_INVISIBLES = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_RE_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_RE_MAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w{2,}\b")
_RE_ACCESO = re.compile(
    r"(?i)\b(teamviewer|anydesk|rustdesk|supremo|goto ?assist)\b"
    r"(?:\s*[:#]\s*[A-Za-z0-9_.-]{4,}|\s+\d{4,12})"
)
_RE_TELEFONO = re.compile(
    r"(?<![\w-])(?:\+?54[\s-]?)?(?:11|2\d{2,3}|3\d{2,3})[\s-]?"
    r"(?:\d{3,4}[\s-]?\d{4}|\d{6,10})(?![\w-])"
)
_RE_SALUDO = re.compile(
    r"(?i)^(hola|buen(os|as)? d[ií]as?|buenas (tardes|noches)|estimad[oa]s?)\b"
    r"[\s,.:;!¡-]*"
)
_RE_CIERRE = re.compile(
    r"(?i)^(saludos|atentamente|abrazo|muchas gracias|gracias)\b[\s,.:;!¡-]*$"
)
_RE_ENCABEZADO = re.compile(r"(?i)^(de|para|cc|asunto|fecha|enviado(?:\s+el)?)\s*:")
_RE_SEPARADOR = re.compile(r"^\s*(?:-{3,}|_{3,}|--)\s*$")
_RE_ATRIBUCION = re.compile(r"(?i)^el .{0,80} escribi[oó]\s*:")
_RE_LEGAL = re.compile(r"(?i)^(este (mensaje|correo)\b|aviso legal\b)")
_RE_REENVIO = re.compile(
    r"(?i)[-_]{3,}\s*(?:mensaje\s+(?:original|reenviado)|forwarded message)[-_]*"
)
_RE_GUIONES = re.compile(r"[-_]{4,}")
_RE_CLAVE = re.compile(
    r"(?i)\b(?:(?:contrase[ñn]a|password|pass)\b\s*[:=]?\s*\S{3,}|"
    r"clave\b\s*[:=]\s*\S{3,})"
)
_RE_CITA = re.compile(
    r"(?i)\s*(?:(?:el|on)\s+.{0,140}?\s+escribi[oó]\s*:|enviado el\s*:|"
    r"original message\s*:?|-{3,}\s*(?:mensaje\s+)?original)"
)
_RE_EXITO = re.compile(
    r"(?i)\b("
    r"qued[oó] (ok|funcionando|solucionado|resuelto|andando)|"
    r"ya funciona|se solucion[oó]|se resolvi[oó]|se normaliz[oó]|"
    r"se corrigi[oó]|se regulariz[oó]|probado (ok|correcto)|qued[oó] ok"
    r")\b"
)


def _recortar(texto: str, tope: int, con_final: bool) -> str:
    """Recorta por palabras. Con `con_final`, conserva el comienzo y sobre todo el
    final: en una respuesta larga la solución suele estar al último."""
    if len(texto) <= tope:
        return texto
    if not con_final:
        corte = texto[:tope]
        return corte.rsplit(" ", 1)[0] if " " in corte else corte
    marca_corte = " [...] "
    inicio = (tope - len(marca_corte)) // 3
    final = tope - len(marca_corte) - inicio
    antes, despues = texto[:inicio], texto[-final:]
    antes = antes.rsplit(" ", 1)[0]
    despues = despues.split(" ", 1)[-1]
    return antes + marca_corte + despues


def limpiar(texto: str | None, tope: int, con_final: bool = False) -> str:
    """Saca HTML, citas, firmas y avisos; redacta datos sensibles; recorta."""
    if not texto:
        return ""
    limpio = _RE_HTML.sub(" ", str(texto)).replace("\r", "")
    limpio = _RE_INVISIBLES.sub("", limpio)
    lineas = []
    for linea in limpio.split("\n"):
        actual = linea.strip()
        if not actual or actual.startswith(">"):
            continue
        if (_RE_ENCABEZADO.match(actual) or _RE_SEPARADOR.match(actual)
                or _RE_ATRIBUCION.match(actual) or _RE_LEGAL.match(actual)
                or _RE_CIERRE.match(actual)):
            continue
        sin_saludo = _RE_SALUDO.sub("", actual)
        if sin_saludo != actual:
            actual = sin_saludo.lstrip(" ,.:;-")
        if actual:
            lineas.append(actual)
    limpio = " ".join(lineas)
    limpio = _RE_REENVIO.sub(" ", limpio)
    corte = _RE_CITA.search(limpio)
    if corte and corte.start() > 0:
        limpio = limpio[:corte.start()]
    limpio = _RE_URL.sub("[url]", limpio)
    limpio = _RE_MAIL.sub("[mail]", limpio)
    limpio = _RE_ACCESO.sub("[acceso-remoto]", limpio)
    limpio = _RE_CLAVE.sub("[clave]", limpio)
    limpio = _RE_TELEFONO.sub("[tel]", limpio)
    limpio = _RE_GUIONES.sub(" ", limpio)
    limpio = _RE_ESPACIOS.sub(" ", limpio).strip()
    limpio = _recortar(limpio, tope, con_final)
    limpio = _RE_ACCESO.sub("[acceso-remoto]", limpio)
    limpio = _RE_CLAVE.sub("[clave]", limpio)
    return _RE_TELEFONO.sub("[tel]", limpio).strip()


def compactar(
    ticket: int,
    asunto: str | None,
    descripcion: str | None,
    conversaciones: list[dict],
) -> dict:
    """Arma el texto mínimo para el modelo y las señales deterministas.

    `conversaciones`: [{"de_cliente": bool, "nota_privada": bool, "texto": str}]
    en orden cronológico.
    """
    tecnicos: list[tuple[bool, str]] = []
    cliente: list[str] = []
    indice_ultimo_tecnico = -1

    for i, conv in enumerate(conversaciones):
        de_cliente = bool(conv.get("de_cliente"))
        privada = bool(conv.get("nota_privada"))
        texto = limpiar(conv.get("texto"), MAX_CLIENTE if de_cliente else MAX_TECNICO,
                        con_final=not de_cliente)
        if not texto:
            continue
        if de_cliente:
            cliente.append(texto)
        else:
            tecnicos.append((privada, texto))
            indice_ultimo_tecnico = i

    reales = [t for _, t in tecnicos if len(t) >= 10 and "fusionad" not in t.lower()]
    solo_fusion = bool(tecnicos) and not reales
    tiene_tecnico = bool(reales)
    cliente_despues = any(
        bool(c.get("de_cliente")) and limpiar(c.get("texto"), 10)
        for c in conversaciones[indice_ultimo_tecnico + 1:]
    )
    exito_tecnico = bool(_RE_EXITO.search(" ".join(t for _, t in tecnicos)))

    partes = [
        f"ASUNTO: {limpiar(asunto, MAX_ASUNTO) or '(sin asunto)'}",
        f"DESCRIPCION: {limpiar(descripcion, MAX_DESCRIPCION) or '(sin descripcion)'}",
    ]
    for privada, texto in tecnicos[-3:]:
        partes.append(("NOTA-PRIV: " if privada else "TEC: ") + texto)
    if cliente:
        partes.append("CLI: " + cliente[-1])
        if len(cliente) > 1:
            partes.append(f"(mensajes del cliente en el ticket: {len(cliente)})")

    return {
        "ticket": int(ticket),
        "texto": "\n".join(partes)[:MAX_TEXTO],
        "asunto_limpio": limpiar(asunto, MAX_ASUNTO) or "(sin asunto)",
        "descripcion_limpia": limpiar(descripcion, MAX_DESCRIPCION) or "(sin descripcion)",
        "tecnicos": [
            {"nota_privada": privada, "texto": texto}
            for privada, texto in tecnicos[-3:]
        ],
        "cliente_texto": cliente[-1] if cliente else None,
        "tiene_tecnico": tiene_tecnico,
        "solo_fusion": solo_fusion,
        "cliente_despues": cliente_despues,
        "exito_tecnico": exito_tecnico,
        "n_tecnicos": len(tecnicos),
    }


def fila_entrada(compacto: dict) -> dict:
    """Fila estable para que Claude analice desde un archivo (entrada/*.jsonl)."""
    return {
        "ticket": compacto["ticket"],
        "asunto": compacto["asunto_limpio"],
        "descripcion": compacto["descripcion_limpia"],
        "tecnico": compacto["tecnicos"],
        "cliente": compacto["cliente_texto"],
        "senales": {
            "tiene_tecnico": compacto["tiene_tecnico"],
            "solo_fusion": compacto["solo_fusion"],
            "cliente_despues": compacto["cliente_despues"],
            "exito_tecnico": compacto["exito_tecnico"],
        },
    }


# --------------------------------------------------------------------------
# Ollama
# --------------------------------------------------------------------------
SISTEMA = (
    "Sos analista de soporte de " + marca.SISTEMA_NOMBRE + ". "
    "Leés tickets ya cerrados y devolvés el diagnóstico del cierre. "
    "Respondés SOLO con JSON válido, sin markdown ni explicación."
)

INSTRUCCION = """Devolvé un objeto JSON con exactamente estas claves:
{"causa": "...", "accion": "...", "modalidad": "respuesta"|"base_datos"|"coordinacion"|null, "gestion": "Usuario"|"Técnico"|"Sistema"|"Externo"|"Infraestructura"|null, "resuelto": "si"|"no"|null, "confianza": 0.0, "producto": "...", "motivo": "...", "categoria": "...", "subcategoria": "...", "prioridad": "..."}

Reglas:
- causa: el problema raíz, una frase de hasta 15 palabras.
- accion: lo que hizo el técnico, hasta 20 palabras.
- modalidad: cómo se resuelve el ticket:
  - "respuesta": solo se responde, por ejemplo se indica la ruta a un listado o pantalla.
  - "base_datos": se ejecuta una acción que modifica datos (INSERT/UPDATE/DELETE, SQL, procedimiento, carga o corrección en la base).
  - "coordinacion": hay que coordinar con el cliente (capacitación, actualización de versión, integración de terminales, visita agendada).
  - null si no surge o es ambiguo.
- gestion: de quién es la gestión, según lo que originó el ticket; en este orden:
  - "Sistema": falla del programa (bug).
  - "Externo": depende de un tercero (organismo fiscal, banco, proveedor externo); no alcanza con que se lo mencione.
  - "Infraestructura": PC, red, servidor, disco, energía, impresora u otro equipo.
  - "Usuario": el cliente lo puede hacer él mismo con nuestra indicación.
  - "Técnico": el cliente no lo puede hacer y lo hace soporte (permisos, datos en la base, configurar), aunque lo haya preguntado.
  - null si no alcanza para saberlo.
- resuelto: "si" solo si el cliente confirma o el técnico deja un resultado claramente exitoso; "no" si quedó sin resolver; null si no se sabe.
- confianza: 0 a 1 según cuán claro es el ticket.
- Si no hay contenido técnico, causa y accion van en null y confianza 0.
- No inventes: usá solo lo que dice el ticket.
- prioridad, por el impacto real: Urgente solo si todo el cliente no puede facturar y no hay alternativa (un solo puesto es Alta; si hay una alternativa manual no es urgente); Alta si falla algo importante o vence una presentación; Media errores o diferencias pero se opera; Baja consultas, altas y configuraciones.
- producto, motivo, categoria, subcategoria y prioridad: usá estos nombres exactos, o null:
""" + clasificacion.lista_compacta() + """
- No copies contraseñas, IDs de acceso remoto, teléfonos ni correos."""


def disponible(modelo: str | None = None) -> tuple[bool, str]:
    """Verifica que Ollama responda y que el modelo esté instalado."""
    modelo = modelo or OLLAMA_LLM_MODEL
    url = OLLAMA_BASE_URL.rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=5) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return False, f"Ollama no responde en {OLLAMA_BASE_URL} ({exc})"
    nombres = [m.get("name", "") for m in datos.get("models", [])]
    if any(n == modelo or n.startswith(modelo + ":") for n in nombres):
        return True, ""
    return False, f"modelo {modelo} no instalado (ollama pull {modelo})"


def redactar(texto: str, modelo: str | None = None, timeout: int | None = None) -> str | None:
    """Pide el diagnóstico a Ollama. Devuelve el texto crudo o None."""
    cuerpo = json.dumps({
        "model": modelo or OLLAMA_LLM_MODEL,
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": INSTRUCCION + "\n\n" + texto},
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 420},
    }).encode("utf-8")
    pedido = urllib.request.Request(
        OLLAMA_BASE_URL.rstrip("/") + "/api/chat",
        data=cuerpo,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(pedido, timeout=timeout or OLLAMA_TIMEOUT) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None
    return (datos.get("message") or {}).get("content")


def parsear_json(respuesta: str | None) -> dict | None:
    """Extrae el primer objeto JSON de la respuesta del modelo."""
    if not respuesta:
        return None
    texto = respuesta.strip()
    if texto.startswith("```"):
        texto = re.sub(r"^```[a-zA-Z]*\s*", "", texto)
        texto = re.sub(r"\s*```$", "", texto)
    try:
        return json.loads(texto)
    except (json.JSONDecodeError, TypeError):
        pass
    encontrado = re.search(r"\{.*\}", texto, re.DOTALL)
    if encontrado:
        try:
            return json.loads(encontrado.group(0))
        except json.JSONDecodeError:
            return None
    return None


# --------------------------------------------------------------------------
# Validación de la salida
# --------------------------------------------------------------------------
def _texto(valor, tope: int) -> str | None:
    if not isinstance(valor, str):
        return None
    limpio = valor.strip().strip('"').strip()
    if limpio.lower() in {"", "null", "none", "n/a", "ninguna", "ninguno", "sin datos"}:
        return None
    limpio = _RE_ACCESO.sub("[acceso-remoto]", limpio)
    limpio = _RE_TELEFONO.sub("[tel]", limpio)
    limpio = _RE_MAIL.sub("[mail]", limpio)
    limpio = _RE_ESPACIOS.sub(" ", limpio).strip()
    return limpio[:tope].strip() or None


def _resuelto(valor) -> str | None:
    if not isinstance(valor, str):
        return None
    limpio = valor.strip().lower()
    if limpio in {"si", "sí", "s", "yes", "true"}:
        return "si"
    if limpio in {"no", "false"}:
        return "no"
    return None


def fila_vacia(ticket: int) -> dict:
    return {"ticket": int(ticket), "causa": None, "accion": None,
            "modalidad": None, "gestion": None, "resuelto": None, "confianza": 0.0,
            **dict.fromkeys(clasificacion.CAMPOS)}


def normalizar(dato: dict | None, compacto: dict, umbral: float = 0.65) -> tuple[dict, str | None]:
    """Valida y ajusta la respuesta del modelo. Devuelve (fila, motivo_dudoso)."""
    ticket = int(compacto["ticket"])
    if not compacto["tiene_tecnico"] or compacto["solo_fusion"]:
        return fila_vacia(ticket), None
    if dato is None:
        return fila_vacia(ticket), "modelo_sin_json"

    causa = _texto(dato.get("causa"), 180)
    accion = _texto(dato.get("accion"), 220)
    modalidad = normalizar_modalidad(dato.get("modalidad"))
    resuelto = _resuelto(dato.get("resuelto"))
    try:
        confianza = float(dato.get("confianza") or 0)
    except (TypeError, ValueError):
        confianza = 0.0
    confianza = max(0.0, min(1.0, confianza))

    motivo = None
    ajustado = False
    if not causa and not accion:
        confianza = 0.0
        motivo = "sin_diagnostico"

    # Regla dura: sin mensaje del cliente posterior ni frase de éxito, no es "si".
    if resuelto == "si" and not compacto["cliente_despues"] and not compacto["exito_tecnico"]:
        resuelto = None
        confianza = min(confianza, umbral)
        ajustado = True

    if motivo is None and not ajustado and confianza < umbral:
        motivo = "baja_confianza"

    return {
        "ticket": ticket,
        "causa": causa,
        "accion": accion,
        "modalidad": modalidad,
        "gestion": normalizar_gestion(dato.get("gestion")),
        **clasificacion.normalizar(dato),
        "resuelto": resuelto,
        "confianza": round(confianza, 2),
    }, motivo
