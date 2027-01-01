@echo off
REM ------------------------------------------------------------------
REM  deli-cierre-etl - circuito de cierre de tickets
REM
REM    menu.bat enlaces <archivo> [aplicar]   enlaces de un diagnosticos.jsonl
REM    menu.bat meses <desde> [hasta]   recolecta carpetas por mes
REM                                     (pausa: set DELI_PAUSA=segundos, default 5)
REM    menu.bat cargar-meses   carga las carpetas por mes, sin parar
REM    menu.bat instalar       instala dependencias
REM    menu.bat test            corre las pruebas
REM ------------------------------------------------------------------
setlocal
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY=py"
where py >nul 2>nul || set "PY=python"

set "ARG=%~1"
if /i "%ARG%"=="instalar" goto instalar
if /i "%ARG%"=="test"     goto test
if /i "%ARG%"=="enlaces"  goto enlaces
if /i "%ARG%"=="meses"    goto meses
if /i "%ARG%"=="cargar-meses" goto cargarmeses
goto uso

:enlaces
if /i "%~3"=="aplicar" (
    %PY% -u -m cli.cargar_enlaces --archivo "%~2" --aplicar
) else (
    %PY% -u -m cli.cargar_enlaces --archivo "%~2"
)
goto fin

:cargarmeses
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\cargar_meses.ps1"
goto fin

:meses
set "M_DESDE=%~2"
set "M_HASTA=%~3"
if "%M_DESDE%"=="" set "M_DESDE=2026-11"
REM Descanso entre partes para no acaparar la base (0 = sin pausa).
if not defined DELI_PAUSA set "DELI_PAUSA=5"
if "%M_HASTA%"=="" (
    %PY% -u -m cli.recolectar_meses --desde %M_DESDE%
) else (
    %PY% -u -m cli.recolectar_meses --desde %M_DESDE% --hasta %M_HASTA%
)
goto fin

:instalar
%PY% -m pip install -r requirements.txt
goto fin

:test
%PY% -m pytest -q
goto fin

:uso
echo Uso: menu.bat enlaces ^<archivo^> [aplicar] ^| meses ^<desde^> [hasta] ^| cargar-meses ^| instalar ^| test

:fin
endlocal
