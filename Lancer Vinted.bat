@echo off
setlocal
set "PY="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%~D\python.exe" set "PY=%%~D\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  echo.
  echo Python n'a pas ete trouve sur cet ordinateur.
  echo Installe Python depuis https://www.python.org/downloads/ puis relance ce fichier.
  echo.
  pause
  exit /b 1
)

rem Verifie les dependances ; les installe au premier lancement sur un nouveau PC.
"%PY%" -c "import PySide6, pypdf" >nul 2>nul
if errorlevel 1 (
  echo Installation des dependances ^(une seule fois par ordinateur^)...
  "%PY%" -m pip install -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo.
    echo L'installation a echoue. Verifie ta connexion Internet puis relance ce fichier.
    echo.
    pause
    exit /b 1
  )
)

echo Lancement de Vinted avec "%PY%" ...
rem On passe le chemin complet du script : ca marche aussi depuis un partage reseau (\\NAS\...),
rem la ou "cd" echouerait sur un chemin UNC.
"%PY%" "%~dp0app.py"
if errorlevel 1 pause
