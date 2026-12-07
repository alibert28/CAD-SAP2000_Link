@echo off
setlocal
cd /d "%~dp0"
title CAD-SAP Link - Instalacion

if defined VIRTUAL_ENV (
    echo ERROR: Desactive el entorno virtual antes de instalar.
    echo INICIAR.bat usa el launcher de Python predeterminado.
    goto error
)
where py.exe >nul 2>&1
if errorlevel 1 (
    echo ERROR: No se encuentra py.exe. Instale Python para Windows.
    goto error
)
where pyw.exe >nul 2>&1
if errorlevel 1 (
    echo ERROR: No se encuentra pyw.exe, necesario para INICIAR.bat.
    goto error
)
py -c "import sys; print('Python:', sys.executable); sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo ERROR: Se necesita Python 3.10 o superior.
    goto error
)
if not exist "%~dp0requirements.txt" (
    echo ERROR: No se encuentra requirements.txt.
    goto error
)
py -m pip --version >nul 2>&1
if errorlevel 1 (
    py -m ensurepip --default-pip
    if errorlevel 1 goto error
)
echo Instalando las dependencias del proyecto...
py -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto error
py -c "import pythoncom, win32com.client, comtypes, tkinter; print('Dependencias verificadas correctamente.')"
if errorlevel 1 goto error

echo.
echo Instalacion completada. Ejecute INICIAR.bat.
pause
exit /b 0

:error
echo.
echo No se pudo completar la instalacion. Revise los errores anteriores.
pause
exit /b 1
