@echo off
chcp 65001 >nul
cd /d "C:\api_met"

set "GIT_EXE=git"
if exist "%ProgramFiles%\Git\cmd\git.exe" set "GIT_EXE=%ProgramFiles%\Git\cmd\git.exe"

set "REMOTE_URL=https://github.com/Kalunga10/estacaoka.git"

if not exist ".git" (
  echo === A inicializar repositorio Git ===
  "%GIT_EXE%" init
  "%GIT_EXE%" branch -M main
)

"%GIT_EXE%" remote get-url origin >nul 2>&1
if errorlevel 1 (
  "%GIT_EXE%" remote add origin "%REMOTE_URL%"
) else (
  "%GIT_EXE%" remote set-url origin "%REMOTE_URL%"
)

echo === Estado ===
"%GIT_EXE%" status -s
echo.

set /p "MSG=Mensagem do commit: "
if "%MSG%"=="" set "MSG=atualizacao"

"%GIT_EXE%" add .
"%GIT_EXE%" commit -m "%MSG%"
if errorlevel 1 (
  echo Nada novo para commitar ou commit cancelado.
)

echo === Sincronizando com o remoto ===
"%GIT_EXE%" pull --rebase origin main
if errorlevel 1 (
  echo Conflito no rebase. Resolva os arquivos, rode "git rebase --continue" e depois "git push -u origin main".
  pause
  exit /b 1
)

"%GIT_EXE%" push -u origin main
pause