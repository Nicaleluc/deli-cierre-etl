# deli-cierre-etl

[![tests](https://github.com/Nicaleluc/deli-cierre-etl/actions/workflows/tests.yml/badge.svg)](https://github.com/Nicaleluc/deli-cierre-etl/actions/workflows/tests.yml)

Cierre de tickets de Freshdesk: toma los resueltos, analiza causa y solución con
un modelo y carga diagnóstico, clasificación y enlaces del grafo en SQL Server.

Trabaja sobre tablas que crean `deli-grafo-sistema-etl` y `deli-freshdesk-etl`;
no funciona solo. Para vincular bugs hacen falta además las de
`deli-azure-devops-sync`.

## Uso automático

```bat
py -u -m cli.analizar_diario --limite 25            :: simula (llama al modelo, no escribe)
py -u -m cli.analizar_diario --limite 25 --aplicar  :: carga
```

Toma los resueltos desde `CIERRE_DESDE` con al menos 2 días. Las reglas del análisis son las de
`etl/luna/reglas.template.txt`.
Para usar reglas propias, copiarla a `config/reglas.local.txt` (no se versiona) y
completarla; el paquete de despliegue tiene que incluirla.

## Configuración propia

Se versionan las plantillas; los archivos `*.local.*` no, y tienen prioridad:

| Plantilla | Archivo local |
|---|---|
| `config/marca.example.json` | `config/marca.local.json` |
| `config/catalogo.template.json` | `config/catalogo.local.json` |
| `etl/luna/reglas.template.txt` | `config/reglas.local.txt` |

Las categorías del catálogo local tienen que coincidir con las de la base. El
paquete de despliegue tiene que incluir los archivos locales.

## Timer

`function_app.py` define `cierre_diario` (Azure Functions): todos los días a las
09:00 UTC (06:00 ART) corre `cli.analizar_diario --aplicar`, con un lock de SQL
Server para no superponerse.

```bat
func azure functionapp publish <function-app> --build remote
```

Configurar como App Settings las variables `SQL_*` y `FOUNDRY_*` (y `DOMAIN` y
`API_KEY` para tickets sin conversaciones). La identidad de la app necesita acceso
a Foundry, y el paquete incluye `config/marca.local.json`.

No desplegar junto con otra Function App que ya corra este CLI.

## Uso por lotes (por mes)

```bat
menu.bat instalar
menu.bat meses 2026-11 2018-12              :: recolecta carpetas por mes
menu.bat cargar-meses                       :: carga lo analizado
menu.bat enlaces <diagnosticos.jsonl> [aplicar]
menu.bat test
```

| CLI | Qué hace |
|---|---|
| `analizar_diario` | Analiza y carga los resueltos sin análisis |
| `analizar_cierre` | Recolecta y compacta un mes (solo lectura); con Ollama también analiza |
| `recolectar_todas` | Recolecta un mes entero en tandas |
| `recolectar_meses` | Recolecta un rango de meses |
| `meses_ticket` | Lista los meses con tickets sin diagnóstico (solo lectura) |
| `cargar_cierre_chat` | Carga un `diagnosticos.jsonl` |
| `registrar_analisis` | Registra los tickets analizados |
| `cargar_enlaces` | Agrega los enlaces del análisis al grafo |

Sin `--aplicar`, los que escriben solo simulan.

## Configuración

1. Copiar `.env.template` a `.env` y completarlo.
2. Copiar `config/marca.example.json` a `config/marca.local.json`: nombre del
   sistema, productos, firma y endpoint de Foundry. No se versiona.

Sin el archivo de marca funciona, pero no clasifica por producto.

## Requisitos
- Python 3.12+ y ODBC Driver 18 for SQL Server.
- Azure AI Foundry para los embeddings y el modelo; en local, `az login`.
- Ollama, solo para analizar lotes en local.

## Base de datos

Se aplican en orden, después del SQL de `deli-grafo-sistema-etl`:

- `sql/001_catalogo_clasificacion.sql`: categorías, subcategorías y sus combinaciones.
- `sql/002_arista_ticket_producto.sql`: relación ticket → producto. Sin este archivo
  el cargador guarda el producto, pero no crea la relación.

## Seguridad
Secretos solo en `.env`. No copiar contraseñas, IDs de acceso remoto, teléfonos
ni correos a los análisis.

## Licencia
MIT.
