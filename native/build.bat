@echo off
REM ============================================================
REM  Build bridge.exe (32-bit x86) - depends on DiskRead.dll SDK
REM  Output: bridge.exe (called via subprocess by the 64-bit host,
REM          used to read DVR raw recording partitions)
REM
REM  Toolchain priority (this repo is self-contained):
REM    1. MinGW under ..\.toolchain\mingw\mingw32  -> build_mingw.bat
REM       (bundled with the repo, nothing to install)
REM    2. Visual Studio 2022 + Windows SDK 10      -> this script
REM
REM  So in a fresh unzip you can just run build.bat with no IDE
REM  installed; it forwards to the bundled MinGW toolchain.
REM
REM  Portable:
REM    - uses %~dp0 to locate this script dir, works from any path
REM    - auto-detects latest VS2022 / MSVC / SDK versions
REM    - override via env vars if auto-detect fails:
REM        set VS_DIR=C:\Program Files\Microsoft Visual Studio\2022\Community
REM        set MSVC_VER=14.44.35207
REM        set SDK_VER=10.0.26100.0
REM
REM  Note: we set INCLUDE/LIB manually instead of calling vcvarsall.bat,
REM        to avoid reg.exe being blocked under sandbox/security policy.
REM ============================================================

setlocal EnableDelayedExpansion
cd /d "%~dp0"

call :find_vs
if not defined VS_DIR (
    if exist "..\.toolchain\mingw\mingw32\bin\g++.exe" (
        echo [info] Visual Studio not found - using bundled MinGW toolchain.
        endlocal
        call "%~dp0build_mingw.bat"
        exit /b %errorlevel%
    )
    echo [ERROR] No C++ toolchain found.
    echo         Either keep ..\.toolchain\mingw\mingw32 with this repo,
    echo         or install VS2022 with "Desktop development with C++",
    echo         or set env var VS_DIR to your VS2022 folder.
    exit /b 1
)

call :find_msvc
set "VCDIR=%VS_DIR%\VC\Tools\MSVC\%MSVC_VER%"

call :find_sdk

echo [info] VS   = %VS_DIR%
echo [info] MSVC = %MSVC_VER%
echo [info] SDK  = %SDK_VER%

if not exist "%SDKDIR%\Include\%SDK_VER%\ucrt\stdio.h" (
    echo [ERROR] Windows SDK %SDK_VER% headers incomplete.
    exit /b 1
)

REM ---- 32-bit (x86) compile environment ----
set "INCLUDE=%VCDIR%\include;%VCDIR%\ATLMFC\include;%SDKDIR%\Include\%SDK_VER%\ucrt;%SDKDIR%\Include\%SDK_VER%\um;%SDKDIR%\Include\%SDK_VER%\shared"
set "LIB=%VCDIR%\lib\x86;%VCDIR%\ATLMFC\lib\x86;%SDKDIR%\Lib\%SDK_VER%\ucrt\x86;%SDKDIR%\Lib\%SDK_VER%\um\x86"
set "PATH=%VCDIR%\bin\Hostx64\x86;%VCDIR%\bin\Hostx64;%PATH%"

REM ---- compile ----
cl /EHsc /O2 /D_CRT_SECURE_NO_WARNINGS /nologo bridge.cpp /link DiskRead.lib
if exist bridge.exe (
    echo BUILD_OK
) else (
    echo BUILD_FAILED
    exit /b 1
)
endlocal
exit /b 0

REM ================= subroutines =================

:find_vs
if defined VS_DIR exit /b 0
for %%e in (Community Professional Enterprise BuildTools) do (
    if not defined VS_DIR (
        if exist "C:\Program Files\Microsoft Visual Studio\2022\%%e\VC\Auxiliary\Build\vcvarsall.bat" (
            set "VS_DIR=C:\Program Files\Microsoft Visual Studio\2022\%%e"
        )
    )
)
exit /b 0

:find_msvc
if defined MSVC_VER exit /b 0
for /f "delims=" %%i in ('dir /b /ad /o-n "%VS_DIR%\VC\Tools\MSVC" 2^>nul') do (
    if not defined MSVC_VER set "MSVC_VER=%%i"
)
exit /b 0

:find_sdk
set "SDKDIR=C:\Program Files (x86)\Windows Kits\10"
if defined SDK_VER exit /b 0
pushd "%SDKDIR%\Include" 2>nul
if errorlevel 1 exit /b 0
for /f "delims=" %%i in ('dir /b /ad /o-n') do (
    if not defined SDK_VER set "SDK_VER=%%i"
)
popd
exit /b 0
