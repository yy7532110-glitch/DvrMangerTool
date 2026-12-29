@echo off
REM ============================================================
REM  Build bridge.exe (32-bit x86) with MinGW-w64 (GCC)
REM
REM  Use this when Visual Studio / MSVC is not installed.
REM  The resulting exe resolves DiskRead.dll exports at runtime
REM  (see bridge_dynload.h), so it does NOT link DiskRead.lib.
REM
REM  Requirement: a i686 (32-bit) mingw-w64 toolchain, e.g. the
REM  MSYS2 packages mingw-w64-i686-{gcc,binutils,headers,crt,
REM  winpthreads,gettext-runtime,libiconv,zlib,zstd,libgcc,gcc-libs}
REM  extracted so that <TOOLCHAIN>\bin\g++.exe exists.
REM
REM  Override the toolchain location with env var MINGW32_BIN.
REM ============================================================

setlocal
cd /d "%~dp0"

if not defined MINGW32_BIN set "MINGW32_BIN=%~dp0..\.toolchain\mingw\mingw32\bin"

if not exist "%MINGW32_BIN%\g++.exe" (
    echo [ERROR] 32-bit g++ not found: %MINGW32_BIN%\g++.exe
    echo         Set env var MINGW32_BIN to your i686 mingw-w64 bin dir.
    exit /b 1
)

set "PATH=%MINGW32_BIN%;%PATH%"

REM gcc needs a writable temp dir; the project dir is always writable.
if not exist "%~dp0.ctmp" mkdir "%~dp0.ctmp"
set "TEMP=%~dp0.ctmp"
set "TMP=%~dp0.ctmp"

REM MSYS2 no longer ships default-manifest.o; an empty object is enough.
if not exist "%MINGW32_BIN%\..\lib\default-manifest.o" (
    > "%~dp0.ctmp\empty.s" echo.
    "%MINGW32_BIN%\as.exe" -o "%MINGW32_BIN%\..\lib\default-manifest.o" "%~dp0.ctmp\empty.s"
)

g++ -O2 -Wall -DBRIDGE_DYNAMIC_DLL -o bridge.exe bridge.cpp -static -s
if errorlevel 1 (
    echo BUILD_FAILED
    exit /b 1
)

echo BUILD_OK
echo Output: %~dp0bridge.exe  (32-bit, statically linked, no DiskRead.lib needed)
endlocal
exit /b 0
