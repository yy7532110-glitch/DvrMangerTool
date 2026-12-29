@echo off
REM ============================================================
REM  DvrMangerTool  -  run from source (no build needed)
REM
REM  Uses the local .venv created by setup.bat.
REM  FFmpeg is found automatically inside third_party\ffmpeg\bin
REM  (see cooclient\ffmpeg_locate.py), no PATH setup required.
REM ============================================================

setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py %*
) else (
    echo [WARN] .venv not found, falling back to system python.
    start "" python main.py %*
)

endlocal
