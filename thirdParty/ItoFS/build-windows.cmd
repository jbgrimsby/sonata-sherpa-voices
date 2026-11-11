@echo off
setlocal
if "%VSCMD_VER%"=="" (
  echo Run this script from an x64 Native Tools command prompt. 1>&2
  exit /b 2
)
rem Optional output directory keeps generated native files out of the source.
set "ITO_SOURCE=%~dp0"
if not "%~1"=="" (
  if not exist "%~1" mkdir "%~1" || exit /b 1
  cd /d "%~1" || exit /b 1
)
cl /nologo /O2 /fp:strict /LD /I"%ITO_SOURCE%include" /Fe:ito_tts.dll "%ITO_SOURCE%ito_api.c" "%ITO_SOURCE%itofs.c" || exit /b 1
