@echo off
setlocal
if "%VSCMD_VER%"=="" (
  echo Run this script from an x64 Native Tools command prompt. 1>&2
  exit /b 2
)
lib /nologo /def:espeak.def /machine:x64 /out:espeak.lib || exit /b 1
cl /nologo /O2 /fp:strict /LD /Iinclude /Fe:ito_tts.dll ito_api.c itofs.c espeak.lib || exit /b 1
