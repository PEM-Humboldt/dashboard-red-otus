@echo off
rem Inicia la interfaz de procesamiento del Dashboard Red OTUS.
rem El codigo permanece organizado dentro de processing.
cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
set "PYTHONW_EXE=%~dp0.venv\Scripts\pythonw.exe"

if not exist "%PYTHON_EXE%" (
  if exist "%~dp0processing\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0processing\.venv\Scripts\python.exe"
    set "PYTHONW_EXE=%~dp0processing\.venv\Scripts\pythonw.exe"
  ) else (
    set "PYTHON_EXE=python"
    set "PYTHONW_EXE=pythonw"
  )
)

"%PYTHON_EXE%" --version >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python. Consulte docs\OPERATION_MANUAL.md.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -c "import sys; sys.path.insert(0, r'%~dp0processing'); from red_otus_pipeline.gui import main" >nul 2>"%TEMP%\red_otus_gui_startup.log"
if errorlevel 1 (
  echo No fue posible cargar la interfaz. Detalle:
  type "%TEMP%\red_otus_gui_startup.log"
  echo.
  echo Consulte docs\OPERATION_MANUAL.md o comparta este mensaje con soporte.
  pause
  exit /b 1
)
del "%TEMP%\red_otus_gui_startup.log" >nul 2>nul

"%PYTHONW_EXE%" --version >nul 2>nul
if errorlevel 1 (
  "%PYTHON_EXE%" "%~dp0processing\run_gui.py"
) else (
  start "" "%PYTHONW_EXE%" "%~dp0processing\run_gui.py"
)
