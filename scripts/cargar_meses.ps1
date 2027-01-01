# Carga sin parar las carpetas por mes (temp\Cloude\YYYY-MM), del mes mas
# nuevo al mas viejo. Vuelve a escanear despues de cada archivo, asi toma
# los meses que se analicen mientras corre. Se corta con Ctrl-C.
#
#   menu.bat cargar-meses
param(
    [string]$Cloude = ''
)
$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
$env:PYTHONIOENCODING = 'utf-8'
$Repo = Split-Path -Parent $PSScriptRoot
if (-not $Cloude) { $Cloude = Join-Path $Repo 'temp\Cloude' }
Set-Location $Repo
$Log = Join-Path $Cloude 'carga_meses.log'
$fallos = @{}       # archivo -> cantidad de intentos fallidos
$reintentar = @{}   # archivo -> no antes de esta hora

function Write-Registro($texto) {
    ("{0} {1}" -f (Get-Date).ToString('s'), $texto) | Tee-Object -FilePath $Log -Append | Out-Host
}

# La carga guarda Decision='nuevo' (tablas de deli-grafo-sistema-etl).
function Test-Migracion {
    $codigo = @'
from etl.conn.db import get_connection
with get_connection() as con:
    cur = con.cursor()
    cur.execute("SELECT definition FROM sys.check_constraints WHERE name='CK_resolucion_Decision_Decision'")
    fila = cur.fetchone()
    print('OK' if fila is None or "'nuevo'" in fila[0] else 'FALTA')
'@
    $salida = $codigo | & py -u - 2>&1
    return (@($salida)[-1] -eq 'OK')
}

function Get-Siguiente {
    $meses = Get-ChildItem $Cloude -Directory |
        Where-Object { $_.Name -match '^\d{4}-\d{2}$' } | Sort-Object Name -Descending
    foreach ($mes in $meses) {
        $archivos = Get-ChildItem (Join-Path $mes.FullName 'diagnosticos*.jsonl') -ErrorAction SilentlyContinue |
            Sort-Object { if ($_.BaseName -match '_(\d+)$') { [int]$Matches[1] } else { 1 } }
        foreach ($a in $archivos) {
            if ($a.LastWriteTime -gt (Get-Date).AddMinutes(-2)) { continue }  # recien escrito
            if ($fallos[$a.FullName] -ge 3) { continue }
            if ($reintentar[$a.FullName] -gt (Get-Date)) { continue }
            return $a
        }
    }
}

Write-Registro 'INICIO cargador mensual'
$aviso = ''
while ($true) {
    $espera = ''
    if (-not (Test-Migracion)) {
        $espera = "la base no acepta Decision='nuevo': revisar el SQL de deli-grafo-sistema-etl"
    } else {
        $archivo = Get-Siguiente
        if (-not $archivo) { $espera = 'no hay archivos pendientes' }
    }
    if ($espera) {
        if ($espera -ne $aviso) { Write-Registro "$espera; reviso cada 5 minutos"; $aviso = $espera }
        Start-Sleep -Seconds 300
        continue
    }
    $aviso = ''
    $carpeta = $archivo.DirectoryName
    $nombre = "{0}\{1}" -f $archivo.Directory.Name, $archivo.Name
    Write-Registro "=== $nombre ==="
    $antes = @(Get-Content $Log).Count
    & py -u -m cli.cargar_cierre_chat --archivo $archivo.FullName --aplicar 2>&1 |
        Tee-Object -FilePath $Log -Append | Out-Host
    $codigo = $LASTEXITCODE
    $resumen = @(Get-Content $Log | Select-Object -Skip $antes) |
        Where-Object { "$_" -match '^resumen:' } | Select-Object -Last 1
    $bien = ($codigo -eq 0) -and ("$resumen" -match "'error':\s*0\b")
    if ($bien) {
        & py -u -m cli.registrar_analisis --archivo $archivo.FullName --modelo "claude (Claude Code)" --dir $carpeta --aplicar 2>&1 |
            Tee-Object -FilePath $Log -Append | Out-Host
        $bien = ($LASTEXITCODE -eq 0)
    }
    if ($bien) {
        $destino = Join-Path $carpeta 'cargados'
        if (-not (Test-Path $destino)) { New-Item -ItemType Directory -Path $destino | Out-Null }
        Move-Item -LiteralPath $archivo.FullName -Destination (Join-Path $destino $archivo.Name) -Force
        Write-Registro "$nombre cargado y movido a cargados\"
    } else {
        $fallos[$archivo.FullName] = 1 + $fallos[$archivo.FullName]
        $reintentar[$archivo.FullName] = (Get-Date).AddMinutes(30)
        Write-Registro ("{0} con errores (intento {1} de 3); sigo con el resto" -f $nombre, $fallos[$archivo.FullName])
        Start-Sleep -Seconds 600
    }
}
