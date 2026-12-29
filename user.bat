@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"

echo === Criar ou Atualizar Superusuario Django ===
set /p "DJANGO_SUPERUSER_USERNAME=Usuario (admin): "
if "%DJANGO_SUPERUSER_USERNAME%"=="" (
    echo [ERRO] O usuario nao pode ficar vazio.
    pause
    exit /b 1
)

set /p "DJANGO_SUPERUSER_EMAIL=E-mail (opcional): "
set /p "DJANGO_SUPERUSER_PASSWORD=Senha: "
if "%DJANGO_SUPERUSER_PASSWORD%"=="" (
    echo [ERRO] A senha nao pode ficar vazia.
    pause
    exit /b 1
)

echo.
echo Salvando superusuario "%DJANGO_SUPERUSER_USERNAME%"...

python manage.py shell -c "import os; from django.contrib.auth import get_user_model; U=get_user_model(); u=os.environ['DJANGO_SUPERUSER_USERNAME']; e=os.environ.get('DJANGO_SUPERUSER_EMAIL',''); p=os.environ['DJANGO_SUPERUSER_PASSWORD']; obj, created = U.objects.get_or_create(username=u, defaults={'email': e}); obj.email=e or obj.email; obj.is_staff=True; obj.is_superuser=True; obj.set_password(p); obj.save(); print('CRIADO' if created else 'ATUALIZADO', u)"

if errorlevel 1 (
    echo [ERRO] Falha ao criar/atualizar superusuario.
    pause
    exit /b 1
)

echo Concluido com sucesso.
pause