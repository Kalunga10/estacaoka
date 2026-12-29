@echo off
setlocal EnableExtensions

rem Muda para a pasta onde este .bat esta guardado (raiz do projeto Django)
cd /d "%~dp0"

echo ========================================================
echo   Migracoes Django - METEO_GO
echo ========================================================

set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"

if not exist "manage.py" (
    echo [ERRO] manage.py nao encontrado em "%cd%".
    pause
    exit /b 1
)

echo A usar: %PYTHON_EXE%
echo.

echo [1/4] A verificar configuracao do projeto (check)...
"%PYTHON_EXE%" manage.py check
if errorlevel 1 goto :erro

echo.
echo [2/4] A gerar migrações (makemigrations)...
"%PYTHON_EXE%" manage.py makemigrations contas meteo_go
if errorlevel 1 goto :erro

echo.
echo [3/4] A aplicar migrações (migrate)...
"%PYTHON_EXE%" manage.py migrate
if errorlevel 1 goto :erro

echo.
echo [4/4] Estado das migrações de meteo_go:
"%PYTHON_EXE%" manage.py showmigrations meteo_go

echo.
echo [OK] Migracoes concluidas com sucesso.
pause
exit /b 0

:erro
echo.
echo [ERRO] Falha durante o processo de migracoes.
pause
exit /b 1