@echo off
call "%SONATA_CPU_VCVARS%" >nul
if errorlevel 1 exit /b %errorlevel%
cl /nologo /LD /O2 /arch:SSE2 /GS- /Zl /GR- /EHs-c- /Brepro %SONATA_CPU_QA_FLAG% "/d1trimfile:%SONATA_CPU_HOME%\\" "%SONATA_CPU_SOURCE%" /Fo"%SONATA_CPU_STAGE%\cpu_probe.obj" /link /NOENTRY /NODEFAULTLIB /MACHINE:X64 /Brepro /OUT:"%SONATA_CPU_STAGE%\sonata_cpu.dll" /IMPLIB:"%SONATA_CPU_STAGE%\sonata_cpu.lib"
exit /b %errorlevel%
