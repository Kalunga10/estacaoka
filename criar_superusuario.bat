@echo off
setlocal

if not defined DATABASE_URL (
  echo ERRO: DATABASE_URL nao definida.
  exit /b 1
)

python manage.py createsuperuser --noinput