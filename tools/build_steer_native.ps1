# Rebuild only Sonata's authoritative STEER C runtime; no model downloads.
param([string] $Compiler = "C:\Program Files\LLVM\bin\clang.exe")
$ErrorActionPreference = "Stop"
$steerProject = Split-Path -Parent $PSScriptRoot
$steerSource = Join-Path $steerProject "thirdParty\SteerTTS"
$steerOutput = Join-Path $steerProject "synthDrivers\sonata_sherpa\_steer\steertts.dll"
Push-Location $steerSource
try {
    $steerUnits = @(Get-ChildItem "src\*.c", "src\front\*.c" | ForEach-Object {
        [IO.Path]::GetRelativePath($steerSource, $_.FullName)
    })
    & $Compiler -shared -std=c11 -O2 -ffp-contract=off -Wno-deprecated-declarations `
        -DSTEERTTS_BUILD -DSTEERTTS_SHARED -Iinclude -Isrc @steerUnits -o $steerOutput
    if ($LASTEXITCODE) { throw "STEER native build failed" }
    $steerBytes = [IO.File]::ReadAllBytes($steerOutput)
    if ([Text.Encoding]::UTF8.GetString($steerBytes) -match '(?i)[A-Z]:\\Users\\|[A-Z]:\\Codex') {
        throw "A local machine path leaked into the native library"
    }
    Get-FileHash -LiteralPath $steerOutput -Algorithm SHA256
} finally { Pop-Location }
