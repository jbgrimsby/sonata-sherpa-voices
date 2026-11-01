# Isolated assessment DLL, not a rebuild/replacement of shipped STEER runtime.
param(
    [Parameter(Mandatory=$true)][string] $OutputPath,
    [string] $Compiler = 'C:\Program Files\LLVM\bin\clang.exe'
)
$ErrorActionPreference = 'Stop'
$auroraProject = Split-Path -Parent $PSScriptRoot
$auroraSource = Join-Path $auroraProject 'thirdParty\SteerTTS'
if (Test-Path -LiteralPath $OutputPath) { throw 'Refusing to overwrite an existing native artifact' }
$auroraOutput = [IO.Path]::GetFullPath($OutputPath)
$auroraParent = Split-Path -Parent $auroraOutput
if (-not (Test-Path -LiteralPath $auroraParent -PathType Container)) { throw 'Output parent must exist' }
$auroraUnits = @(Get-ChildItem -LiteralPath (Join-Path $auroraSource 'src\front') -Filter '*.c' | ForEach-Object { $_.FullName })
$auroraUnits += Join-Path $auroraSource 'src\st_base.c'
$auroraUnits += Join-Path $PSScriptRoot 'aurora_frontend_bridge.c'
& $Compiler -shared -std=c11 -O2 -ffp-contract=off -Wno-deprecated-declarations `
    "-I$auroraSource\include" "-I$auroraSource\src" @auroraUnits -o $auroraOutput
if ($LASTEXITCODE) { throw 'Aurora frontend build failed' }
Get-FileHash -LiteralPath $auroraOutput -Algorithm SHA256
