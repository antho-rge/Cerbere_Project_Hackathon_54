@echo off
setlocal
cd /d "%~dp0"
set "CONFIG=poste.toml"
set "PYTHONUTF8=1"
set "LANCEUR=uv run --python 3.12 python"
if exist ".venv\Scripts\python.exe" set "LANCEUR=.venv\Scripts\python.exe"
if "%LANCEUR:~0,2%"=="uv" (
  where uv >nul 2>nul
  if errorlevel 1 (
    echo uv est introuvable. Installer uv, voir README.md, partie Installation sous Windows.
    pause
    exit /b 1
  )
)
if not exist "%CONFIG%" (
  %LANCEUR% -m largebande.poste "%CONFIG%"
  if errorlevel 1 (
    echo La preparation du poste a echoue.
    pause
    exit /b 1
  )
)
%LANCEUR% -m largebande.cli --config "%CONFIG%" --ouvrir-carte %*
pause
