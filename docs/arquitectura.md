# Arquitectura

`deli-cierre-etl` es dueño de todo el circuito de cierre de tickets. `deli-grafo-sistema-etl` queda como dueño del modelo, los patrones y la expansión del grafo.

## 1. Análisis y recolección (solo lectura)

```
freshdesk.Ticket + Conversacion
        │  cli.analizar_cierre --recolectar
        ▼
entrada/r<ronda>/parte_NN.jsonl  (35 tickets por parte, texto compactado)
        │  Claude u Ollama (reglas: etl/luna/reglas.template.txt)
        ▼
partes/r<ronda>_parte_NN.jsonl
        │  scripts/tandas.py unir <ronda>
        ▼
diagnosticos_<ronda>.jsonl
```

- `cli.analizar_cierre`: SELECT parametrizado + compactado (`etl/analisis/cierre.py`).
  Trabaja por mes (`--mes YYYY-MM` o carpeta `<YYYY-MM>`): `EstadoId IN (4,5)`,
  `FechaCreacion` del mes y sin diagnóstico previo.
- `cli.recolectar_todas`: corre `analizar_cierre --recolectar` en tandas y mantiene
  `recolecta_estado.json`.
- `cli.recolectar_meses`: genera/recolecta las carpetas `temp/Cloude/<YYYY-MM>/`
  de un rango de meses, de mayor a menor.

## 2. Carga de lotes (escritura)

```
diagnosticos_<ronda>.jsonl
        │  cli.cargar_cierre_chat --aplicar
        ├─ embebe la causa (Foundry 768) y la compara con los patrones
        ├─ resolucion.Diagnostico (Modelo='cierre') + Decision + modalidad
        ├─ mundo.Relacion ticket_patron + proyección a grafo.*
        └─ entrada/r<ronda>/_meta.json (bloque carga) + AnalisisTicket.CargadoEn
        │  cli.registrar_analisis --aplicar
        ▼
resolucion.AnalisisTicket
        │  mover el JSONL a temp/Cloude/cargados/
        ▼
```

- `cli.cargar_cierre_chat`: cargador de lotes, idempotente (salta tickets con
  decisión), con reintentos de conexión SQL.
- `cli.registrar_analisis`: registra los tickets analizados en
  `resolucion.AnalisisTicket`.
- `scripts/cargar_meses.ps1`: carga las carpetas por mes (carga, registra y
  mueve a `cargados/`).
- `scripts/recolectar_meses.ps1`: wrapper de `cli.recolectar_meses`.

## 3. Cierre diario (automático)

`cli.analizar_diario` toma los tickets resueltos sin analizar, los pasa por el
modelo con las reglas de `etl/luna/reglas.template.txt` y los carga y enlaza en la misma corrida
(`etl/dominios/cierre/diario.py`). El timer `cierre_diario` de `function_app.py`
lo corre todos los días a las 09:00 UTC.

## 4. Enlaces del análisis al grafo

```
diagnosticos_<ronda>.jsonl ─┐
entrada/r<ronda>/parte_*   ─┼─> enlaces.py (reglas puras) ─> repositorio.py ─> mundo.Relacion
grafo.Nodo (tabla, conocimiento) ─┘                                      └─> grafo.Arista
```

1. `cargar_enlaces` lee el análisis y las notas del técnico de la ronda.
2. `enlaces.py` extrae fusiones, tablas citadas y ids de artículo, sin tocar la base.
3. `repositorio.py` resuelve contra nodos existentes, escribe `mundo.Relacion`
   (idempotente, `Fuente = 'cierre'`) y proyecta a `grafo.Arista`.

## Reglas
- Solo se enlaza a nodos que ya existen. Nada se inventa ni se crea (ni tags, ni artículos).
- Confianza: fusión 0,95; tabla citada en SQL 0,8; artículo indicado 0,7.
- Tipos permitidos por el SQL de `deli-grafo-sistema-etl` y `sql/002_arista_ticket_producto.sql`
  (CHECK de `mundo.Relacion` y `grafo.Arista`, y `grafo.AristaTipoValido`).
- SQL siempre parametrizado; secrets solo en `.env` (heredado de `../.env` si falta).
