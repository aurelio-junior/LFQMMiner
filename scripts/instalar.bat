@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
echo ============================================
echo   LFQMMiner - instalacao (uma vez so)
echo ============================================
where py >nul 2>nul
if errorlevel 1 (
  echo [ERRO] Python nao encontrado. Instale o Python 3.12 em https://www.python.org/downloads/
  echo        e marque "Add python.exe to PATH" na primeira tela do instalador.
  pause
  exit /b 1
)
py -3 -m venv .venv
if errorlevel 1 ( echo [ERRO] nao foi possivel criar o ambiente .venv & pause & exit /b 1 )
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 ( echo [ERRO] falha ao instalar as bibliotecas - confira a internet & pause & exit /b 1 )
echo.
echo Instalado! Para abrir: clique duas vezes em "abrir_LFQMMiner.bat"
pause
