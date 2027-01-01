param(
    [string]$Desde = '2026-11',
    [string]$Hasta = '2018-12',
    [int]$Tanda = 1000,
    [string]$Base = ''
)
$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
$env:PYTHONIOENCODING = 'utf-8'
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

$argumentos = @('-u', '-m', 'cli.recolectar_meses', '--desde', $Desde, '--hasta', $Hasta, '--tanda', "$Tanda")
if ($Base) { $argumentos += @('--base', $Base) }
& py @argumentos
