param(
    [Parameter(Mandatory=$true)][string]$BuildDirectory,
    [Parameter(Mandatory=$true)][string]$OnnxRuntimeSdk,
    [Parameter(Mandatory=$true)][string]$SentencePieceSource,
    [Parameter(Mandatory=$true)][string]$DrLibsSource,
    [Parameter(Mandatory=$true)][string]$BuildTools,
    [string]$Compiler = 'C:\Program Files\LLVM\bin\clang-cl.exe',
    [string]$DeveloperEnvironment = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$source = (Resolve-Path (Join-Path $project 'thirdParty\PocketTTS.cpp')).Path
$build = [IO.Path]::GetFullPath($BuildDirectory)
if ($build -eq $source -or $build.StartsWith($source+'\',[StringComparison]::OrdinalIgnoreCase)) {
    throw 'Use bounded external build staging, not the source folder'
}
$env:SONATA_POCKET_SOURCE = $source
$env:SONATA_POCKET_BUILD = $build
$env:SONATA_POCKET_OUTPUT = Join-Path $build 'bin'
$env:SONATA_POCKET_COMPILER = (Resolve-Path -LiteralPath $Compiler).Path
$env:SONATA_POCKET_VCVARS = (Resolve-Path -LiteralPath $DeveloperEnvironment).Path
$nativeCmake = Join-Path $BuildTools '..\cmake\data\bin\cmake.exe'
if (-not (Test-Path -LiteralPath $nativeCmake)) { $nativeCmake = Join-Path $BuildTools 'cmake.exe' }
$env:SONATA_POCKET_CMAKE = (Resolve-Path -LiteralPath $nativeCmake).Path
$env:SONATA_POCKET_NINJA = (Resolve-Path (Join-Path $BuildTools 'ninja.exe')).Path
$env:SONATA_POCKET_ORT = (Resolve-Path -LiteralPath $OnnxRuntimeSdk).Path
$env:SONATA_POCKET_SPM = (Resolve-Path -LiteralPath $SentencePieceSource).Path
$env:SONATA_POCKET_DR = (Resolve-Path -LiteralPath $DrLibsSource).Path
if ((Get-Content (Join-Path $env:SONATA_POCKET_ORT 'VERSION_NUMBER') -Raw).Trim() -ne '1.23.2') {
    throw 'This build must preserve pinned ONNX Runtime1.23.2'
}
if ((Get-Content (Join-Path $env:SONATA_POCKET_SPM 'VERSION.txt') -Raw).Trim() -ne '0.2.1') {
    throw 'This build must preserve pinned SentencePiece0.2.1'
}
$buildUserPrefix = [Environment]::GetFolderPath('UserProfile')
$forwardPrefix = $buildUserPrefix.Replace('\','/')
$env:SONATA_POCKET_FLAGS = "/DWIN32 /D_WINDOWS /EHsc /utf-8 /clang:-ffile-prefix-map=$buildUserPrefix=/source /clang:-ffile-prefix-map=$forwardPrefix=/source"
& (Join-Path $PSScriptRoot 'build_pocket_native.cmd')
if ($LASTEXITCODE) { throw "Pocket native build failed: $LASTEXITCODE" }
& (Join-Path $env:SONATA_POCKET_OUTPUT 'pocket-text-tests.exe')
if ($LASTEXITCODE) { throw 'Native locale/text tests failed' }
Write-Output (Get-FileHash (Join-Path $env:SONATA_POCKET_OUTPUT 'pocket_tts.dll') -Algorithm SHA256)
