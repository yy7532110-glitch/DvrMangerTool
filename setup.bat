@echo off
REM ============================================================
REM  DvrMangerTool  -  one-time environment setup
REM
REM  Creates a local virtual environment (.venv) and installs
REM  all Python dependencies. Everything stays inside this repo.
REM
REM  Requirements:
REM    - Python 3.10+ (64-bit) on PATH, or set PYTHON_EXE
REM    - Internet access for pip
REM
REM  After this succeeds:
REM    run.bat        - start the GUI from source
REM    build.bat      - build the exe packages
REM ============================================================

setlocal
cd /d "%~dp0"

if defined PYTHON_EXE (
    set "PYBASE=%PYTHON_EXE%"
) else (
    set "PYBASE=python"
)

"%PYBASE%" --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.10+ 64-bit and add it to PATH,
    echo         or set PYTHON_EXE to the full path of python.exe.
    exit /b 1
)

echo Using Python:
"%PYBASE%" --version

if not exist ".venv\Scripts\python.exe" (
    echo === creating .venv ===
    "%PYBASE%" -m venv .venv
    if errorlevel 1 (
        echo [ERROR] failed to create virtual environment
        exit /b 1
    )
) else (
    echo === .venv already exists, reusing ===
)

echo === upgrading pip ===
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto fail

echo === installing requirements ===
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo === installing build tools (pyinstaller / pillow) ===
".venv\Scripts\python.exe" -m pip install pyinstaller pillow
if errorlevel 1 goto fail

echo.
echo SETUP_OK
echo   run.bat    - launch from source
echo   build.bat  - build exe
goto end

:fail
echo.
echo SETUP_FAILED - check the pip output above.
exit /b 1

:end
endlocal
