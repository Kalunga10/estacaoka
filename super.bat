@echo off
chcp 65001 >nul
cd /d "C:\api_met"

if exist ".venv\Scripts\activate.bat" (
  call ".venv\Scripts\activate.bat"
) else (
  echo Aviso: .venv nao encontrada, usando o Python global.
)

python -c "import dj_database_url" >nul 2>&1
if errorlevel 1 (
  echo.
  echo === A instalar dj-database-url no .venv ===
  if exist "requirements.txt" (
    pip install -r requirements.txt
  ) else (
    pip install dj-database-url
  )
  if errorlevel 1 (
    echo Falha ao instalar dependencias.
    pause
    exit /b 1
  )
)

echo.
echo Cole a EXTERNAL DATABASE URL do Render (comeca com postgresql:// ou postgres://)
set /p "DATABASE_URL=URL do banco: "

if "%DATABASE_URL%"=="" (
  echo Nenhuma URL informada. Saindo...
  pause
  exit /b 1
)

echo.
echo === Aplicando migracoes ===
python manage.py migrate
if errorlevel 1 (
  echo Falha ao aplicar migracoes.
  set "DATABASE_URL="
  pause
  exit /b 1
)

echo.
echo === Criando superutilizador ===
python manage.py createsuperuser

set "DATABASE_URL="
echo.
pause