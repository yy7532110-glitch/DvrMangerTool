@echo off
REM ============================================================
REM  DvrMangerTool build script (Windows)
REM
REM  Self-contained: FFmpeg and the native bridge are already
REM  inside this repo (third_party\ffmpeg\bin, native\). No
REM  external path or env var is required.
REM
REM  Builds BOTH packages into dist\ :
REM    dist\DvrMangerTool\DvrMangerTool.exe   (onedir, recommended)
REM    dist\DvrMangerTool.exe                 (onefile, single file)
REM
REM  Prerequisites (run once):
REM    setup.bat          - creates .venv and installs requirements
REM
REM  Always use the .spec files. They already include ffmpeg,
REM  native\bridge.exe, native\DiskRead.dll, the tempdir runtime
REM  hook and uac_admin=True (manifest requireAdministrator).
REM  Do NOT build with a raw pyinstaller command line - it will
REM  miss those and produce a broken exe.
REM ============================================================

setlocal
cd /d "%~dp0"

REM ---- pick python: prefer local venv, then system python ----
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
    echo [WARN] .venv not found, using system python. Run setup.bat first.
)

REM ---- sanity: bundled ffmpeg present ----
if not exist "third_party\ffmpeg\bin\ffmpeg.exe" (
    echo [ERROR] third_party\ffmpeg\bin\ffmpeg.exe not found.
    echo         FFmpeg is bundled with this repo - check it was extracted fully.
    exit /b 1
)
if not exist "third_party\ffmpeg\bin\ffprobe.exe" (
    echo [ERROR] third_party\ffmpeg\bin\ffprobe.exe not found.
    exit /b 1
)
if not exist "native\bridge.exe" (
    echo [ERROR] native\bridge.exe not found.
    exit /b 1
)

echo === 1/2  onedir ===
"%PY%" -m PyInstaller --noconfirm --workpath build_dir --distpath dist CooClient.spec
if errorlevel 1 goto fail

echo === 2/2  onefile ===
"%PY%" -m PyInstaller --noconfirm --workpath build_static --distpath dist CooClient_static.spec
if errorlevel 1 goto fail

"%PY%" tools\release_files.py
if errorlevel 1 goto fail

echo.
echo BUILD_OK
echo   dist\DvrMangerTool\DvrMangerTool.exe    (onedir)
echo   dist\DvrMangerTool.exe                  (onefile)
echo Optional: "%PY%" tools\make_zip.py  to produce a portable zip.
goto end

:fail
echo.
echo BUILD_FAILED - check output above.
exit /b 1

:end
endlocal
