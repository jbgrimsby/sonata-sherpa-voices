# Build the pinned source in this checkout, never ship an assessment DLL.
param([string] $TargetDirectory = (Join-Path $PSScriptRoot '..\build\phonon'))
$ErrorActionPreference='Stop'
$project=Split-Path -Parent $PSScriptRoot
$source=Join-Path $project 'thirdParty\Phonon'
$buildHome=[Environment]::GetFolderPath('UserProfile')
$prior=@{}
foreach ($name in 'CARGO_TARGET_DIR','CARGO_BUILD_JOBS','RUSTFLAGS','CFLAGS','CXXFLAGS') {
    $prior[$name]=[Environment]::GetEnvironmentVariable($name,'Process')
}
Push-Location $source
try {
    $env:CARGO_TARGET_DIR=$TargetDirectory
    $env:CARGO_BUILD_JOBS='2'
    $forward=$buildHome.Replace('\','/')
    $env:RUSTFLAGS="-C target-cpu=x86-64-v3 --remap-path-prefix=$buildHome=/source --remap-path-prefix=$forward=/source"
    $env:CFLAGS="/d1trimfile:$buildHome\"
    $env:CXXFLAGS=$env:CFLAGS
    & (Join-Path $buildHome '.cargo\bin\cargo.exe') build --release --locked --offline --jobs 2 --target x86_64-pc-windows-msvc -p ptts-ffi
    if ($LASTEXITCODE) { throw 'Pinned Phonon build failed' }
    $dll=Join-Path $TargetDirectory 'x86_64-pc-windows-msvc\release\ptts_ffi.dll'
    $contents=[Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($dll))
    if ($contents -match '(?i)[A-Z]:[\\/]Users[\\/]|[A-Z]:[\\/]Codex') {
        throw 'Local path in Phonon DLL; inspect before shipping'
    }
    $output=Join-Path $project 'synthDrivers\sonata_sherpa\_phonon'
    [IO.Directory]::CreateDirectory($output) | Out-Null
    Copy-Item -LiteralPath $dll -Destination (Join-Path $output 'ptts_ffi.dll')
    Get-FileHash -LiteralPath (Join-Path $output 'ptts_ffi.dll') -Algorithm SHA256
} finally {
    Pop-Location
    foreach ($name in $prior.Keys) { [Environment]::SetEnvironmentVariable($name,$prior[$name],'Process') }
}
