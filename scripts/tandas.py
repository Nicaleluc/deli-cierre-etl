"""Estado y unión de las tandas de análisis de tickets.

  py -I scripts/tandas.py siguiente      -> imprime el id desde el cual seguir (t.Id < ese)
  py -I scripts/tandas.py estado         -> rondas, tickets, recolectados, partes sin unir y dudosos
  py -I scripts/tandas.py unir <ronda>     -> une partes\\r<ronda>_parte_*.jsonl en
                                            diagnosticos[_<ronda>].jsonl y valida

En `unir`, si un ticket aparece en más de una parte gana la última (orden
alfabético): las correcciones van en `partes/r<ronda>_parte_99.jsonl`.
Los tickets volcados a `entrada/r<ronda>/parte_*.jsonl` pero todavía sin
analizar se informan como `faltantes`.
"""
import glob
import importlib.util
import json
import os
import sys

DIR_BASE = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))  # raíz de deli-cierre-etl
DIR = os.path.join(DIR_BASE, "temp", "Cloude")


sys.path.insert(0, DIR_BASE)  # clasificacion.py lee config.marca
_SPEC = importlib.util.spec_from_file_location(
    "clasificacion_cierre", os.path.join(DIR_BASE, "etl", "analisis", "clasificacion.py"))
CLASIFICACION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(CLASIFICACION)
from config import marca


def _configurar_dir(valor=None):
    """Fija la carpeta base: --dir, DELI_CLOUDE_DIR o temp\\Cloude."""
    global DIR
    if valor:
        DIR = os.path.abspath(valor)
    elif (os.environ.get("DELI_CLOUDE_DIR") or "").strip():
        DIR = os.path.abspath(os.environ["DELI_CLOUDE_DIR"].strip())


def _partes(ruta):
    return os.path.join(DIR, "partes", ruta)


def _diagnosticos():
    """Rondas en la raíz (pendientes) y en `cargados/` (ya subidas)."""
    return (sorted(glob.glob(os.path.join(DIR, "diagnosticos*.jsonl"))) +
            sorted(glob.glob(os.path.join(DIR, "cargados", "diagnosticos*.jsonl"))))


def ids_hechos():
    ids = {}
    for f in _diagnosticos() + sorted(glob.glob(_partes("*.jsonl"))):
        for l in open(f, encoding="utf-8-sig"):
            if not l.strip():
                continue
            try:
                ticket = json.loads(l).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                ids.setdefault(ticket, os.path.basename(f))
    return ids


def valida(o):
    """Esquema de una fila: ticket, causa, accion, modalidad, resuelto, confianza."""
    if not isinstance(o, dict):
        return False
    if not isinstance(o.get("ticket"), int) or isinstance(o.get("ticket"), bool):
        return False
    for clave, tope in (("causa", 400), ("accion", 400)):
        valor = o.get(clave)
        if valor is not None and (not isinstance(valor, str) or len(valor) > tope):
            return False
    if o.get("modalidad") not in (None, "respuesta", "base_datos", "coordinacion"):
        return False
    if o.get("gestion") not in (None, "Usuario", "Técnico", "Sistema", "Externo",
                                "Infraestructura"):
        return False
    limpio = CLASIFICACION.normalizar(o)
    if any(o.get(k) is not None and limpio[k] is None for k in CLASIFICACION.CAMPOS):
        return False
    if o.get("resuelto") not in ("si", "no", None):
        return False
    confianza = o.get("confianza")
    if not isinstance(confianza, (int, float)) or isinstance(confianza, bool):
        return False
    if not 0 <= confianza <= 1:
        return False
    return _valida_enlaces(o)


EXTERNOS = ("fiscal", "proveedor", "red", "cliente") + marca.EXTERNOS


def _lista(valor, tope, tipo):
    if valor is None:
        return True
    if not isinstance(valor, list) or len(valor) > tope:
        return False
    return all(isinstance(v, tipo) and not isinstance(v, bool) for v in valor)


def _valida_enlaces(o):
    """Campos opcionales de enlace al grafo; el vocabulario real se valida al cargar.

    tags: hasta 4, minuscula sin digitos ni simbolos (misma regla que es_tag_valida).
    conocimiento: ids de conocimiento.Articulo existentes (hasta 3).
    objetos: tablas reales tipo dbo.Tabla (hasta 6).
    version: version del producto mencionada (p. ej. 1.2.3.4).
    externo: causa fuera del sistema, solo con resuelto no/null.
    fusionado_con: tickets fusionados (los detecta el script desde la entrada).
    """
    if not (_lista(o.get("tags"), 4, str) and _lista(o.get("conocimiento"), 3, int)
            and _lista(o.get("objetos"), 6, str) and _lista(o.get("fusionado_con"), 10, int)):
        return False
    for tag in o.get("tags") or []:
        if (not tag or len(tag) > 40 or tag != tag.lower() or len(tag.split()) > 4
                or any(c.isdigit() or c in "/,.;:()[]{}" for c in tag)):
            return False
    for objeto in o.get("objetos") or []:
        if len(objeto) > 120 or " " in objeto:
            return False
    version = o.get("version")
    if version is not None and (not isinstance(version, str) or len(version) > 20):
        return False
    return o.get("externo") in (None,) + EXTERNOS


def siguiente():
    ids = ids_hechos()
    print(min(ids) if ids else "SIN_HISTORIAL")


def _filas(rutas):
    """Fila válida por ticket; la última ruta gana."""
    salida = {}
    for ruta in rutas:
        for l in open(ruta, encoding="utf-8-sig"):
            if not l.strip():
                continue
            try:
                o = json.loads(l)
            except json.JSONDecodeError:
                continue
            if valida(o):
                salida[o["ticket"]] = o
    return salida


def _ronda_diagnostico(nombre):
    if nombre == "diagnosticos.jsonl":
        return 1
    sufijo = nombre[len("diagnosticos_"):-len(".jsonl")]
    return int(sufijo) if sufijo.isdigit() else None


def _tickets(rutas):
    """Solo los ids, sin exigir el esquema de salida (sirve para entrada/)."""
    salida = set()
    for ruta in rutas:
        for l in open(ruta, encoding="utf-8-sig"):
            if not l.strip():
                continue
            try:
                ticket = json.loads(l).get("ticket")
            except json.JSONDecodeError:
                continue
            if isinstance(ticket, int):
                salida.add(ticket)
    return salida


def _recolectados():
    """Tickets volcados por ronda a entrada/r<ronda>/parte_*.jsonl."""
    salida = {}
    for ruta in sorted(glob.glob(os.path.join(DIR, "entrada", "r*", "parte_*.jsonl"))):
        ronda = os.path.basename(os.path.dirname(ruta))[1:]
        if ronda.isdigit():
            salida.setdefault(int(ronda), set()).update(_tickets([ruta]))
    return salida


def estado():
    """Qué tickets ya pasaron: rondas cerradas, partes en curso y dudosos."""
    cerradas = {}
    for ruta in _diagnosticos():
        ronda = _ronda_diagnostico(os.path.basename(ruta))
        if ronda is not None:
            cerradas[ronda] = _filas([ruta])

    en_curso = {}
    sueltas = {}
    for ruta in sorted(glob.glob(_partes("*.jsonl"))):
        nombre = os.path.basename(ruta)
        if not nombre.startswith("r"):
            sueltas.update(_filas([ruta]))
            continue
        prefijo = nombre.split("_")[0][1:]
        if prefijo.isdigit():
            en_curso.setdefault(int(prefijo), {}).update(_filas([ruta]))

    todos = {}
    for ronda in sorted(cerradas):
        todos.update(cerradas[ronda])
    for ronda in sorted(en_curso):
        todos.update(en_curso[ronda])
    todos.update(sueltas)

    if cerradas:
        print("rondas cerradas: " + ", ".join(
            f"{r}={len(cerradas[r])}" for r in sorted(cerradas)))
    pendientes = {r: set(en_curso[r]) - set(cerradas.get(r, {})) for r in en_curso}
    pendientes = {r: t for r, t in pendientes.items() if t}
    if pendientes:
        print("en curso: " + ", ".join(
            f"r{r}={len(t)} sin unir" for r, t in sorted(pendientes.items())))
    else:
        print("partes sin unir: 0")
    for ronda, tickets in sorted(_recolectados().items()):
        sin_analizar = tickets - set(todos)
        if sin_analizar:
            print(f"recolectado r{ronda}: {len(tickets)} | sin analizar: {len(sin_analizar)}")
    if sueltas:
        print(f"partes sin ronda: {len(sueltas)}")
    print(f"tickets unicos: {len(todos)} | min: {min(todos) if todos else '-'} | "
          f"max: {max(todos) if todos else '-'}")

    for ruta in sorted(glob.glob(os.path.join(DIR, "revisar_r*.jsonl"))):
        nombre = os.path.basename(ruta)
        ronda = nombre[len("revisar_r"):-len(".jsonl")]
        if not ronda.isdigit():
            continue
        dudosos = _filas([ruta])
        final = cerradas.get(int(ronda)) or en_curso.get(int(ronda)) or {}
        sin_corregir = [
            t for t, o in dudosos.items()
            if t in final and all(final[t].get(k) == o.get(k)
                                  for k in ("causa", "accion", "modalidad", "gestion", *CLASIFICACION.CAMPOS,
                                            "resuelto", "confianza"))
        ]
        print(f"revisar r{ronda}: {len(dudosos)} dudosos | sin corregir: {len(sin_corregir)}")


def unir(ronda):
    propio = "diagnosticos.jsonl" if int(ronda) == 1 else f"diagnosticos_{ronda}.jsonl"
    prev = {t: f for t, f in ids_hechos().items() if f != propio}
    partes = sorted(glob.glob(_partes(f"r{ronda}_parte_*.jsonl")))
    filas, malas = {}, 0
    for f in partes:
        for l in open(f, encoding="utf-8-sig"):
            if not l.strip():
                continue
            try:
                o = json.loads(l)
            except json.JSONDecodeError:
                malas += 1
                continue
            if not valida(o):
                malas += 1
                continue
            filas[o["ticket"]] = json.dumps(o, ensure_ascii=False)
    nombre = "diagnosticos.jsonl" if int(ronda) == 1 else f"diagnosticos_{ronda}.jsonl"
    salida = os.path.join(DIR, nombre)
    solapes = [t for t in filas if prev.get(t) and not prev[t].startswith(f"r{ronda}_parte_")]
    rec = _tickets(sorted(glob.glob(
        os.path.join(DIR, "entrada", f"r{ronda}", "parte_*.jsonl"))))
    extra = f", recolectados={len(rec)}, faltantes={len(rec - set(filas))}" if rec else ""
    if not filas:
        print(f"sin filas para la ronda {ronda}: no se escribio {nombre}{extra}")
        return
    open(salida, "w", encoding="utf-8").write("\n".join(filas.values()) + "\n")

    aviso = f"{salida}: {len(filas)} lineas, invalidas={malas}, " \
            f"solapadas_con_otras_rondas={len(solapes)}{extra}"
    revisar = os.path.join(DIR, f"revisar_r{ronda}.jsonl")
    if os.path.exists(revisar):
        dudosos, sin_cambios = {}, []
        for l in open(revisar, encoding="utf-8-sig"):
            if not l.strip():
                continue
            try:
                o = json.loads(l)
            except json.JSONDecodeError:
                continue
            dudosos[o.get("ticket")] = o
        for ticket, o in dudosos.items():
            if ticket not in filas:
                continue
            final = json.loads(filas[ticket])
            if all(final.get(k) == o.get(k) for k in ("causa", "accion", "modalidad", "gestion", *CLASIFICACION.CAMPOS,
                                                      "resuelto", "confianza")):
                sin_cambios.append(ticket)
        aviso += f", revisar={len(dudosos)}, sin_cambios={len(sin_cambios)}"
        if sin_cambios:
            aviso += f" ({', '.join(str(t) for t in sin_cambios[:10])})"
    print(aviso)


def _arg_dir(argv):
    """Separa `--dir <ruta>` / `--dir=<ruta>` del resto de los argumentos."""
    resto, valor, i = [], None, 0
    while i < len(argv):
        a = argv[i]
        if a in ("--dir", "-d") and i + 1 < len(argv):
            valor, i = argv[i + 1], i + 2
            continue
        if a.startswith("--dir="):
            valor, i = a.split("=", 1)[1], i + 1
            continue
        resto.append(a)
        i += 1
    return valor, resto


if __name__ == "__main__":
    dir_arg, argv = _arg_dir(sys.argv[1:])
    _configurar_dir(dir_arg)
    if argv[:1] == ["siguiente"]:
        siguiente()
    elif argv[:1] == ["estado"]:
        estado()
    elif argv[:1] == ["unir"]:
        unir(argv[1])
    else:
        print(__doc__)
