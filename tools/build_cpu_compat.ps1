param(
    [Parameter(Mandatory=$true)][string]$Stage,
    [ValidateSet('all','probe','phonon','pocket')][string]$Component='all',
    [string]$CMake='C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe',
    [switch]$RunRustTests,
    [switch]$RunTokenizerChecks,
    [switch]$TestsOnly,
    [ValidateSet('x86-64','x86-64-v3')][string]$CpuProfile='x86-64',
    [int]$Jobs=2
)
$ErrorActionPreference='Stop'
if ($TestsOnly -and ($Component -ne 'pocket' -or -not ($RunRustTests -or $RunTokenizerChecks))) {
    throw 'TestsOnly requires Component pocket and an explicit Pocket test switch'
}
$project=Split-Path -Parent $PSScriptRoot
$stagePath=[IO.Path]::GetFullPath($Stage)
if ($stagePath.StartsWith($project,[StringComparison]::OrdinalIgnoreCase)) { throw 'Use external build staging' }
& (Join-Path $project 'speechRuntime\python.exe') (Join-Path $PSScriptRoot 'storage_preflight.py') --destination $stagePath --peak-bytes 17179869184 --system-temp-peak-bytes 1048576
if ($LASTEXITCODE) { throw 'Storage admission failed' }
[IO.Directory]::CreateDirectory($stagePath) | Out-Null
$names=@('TEMP','TMP','CARGO_TARGET_DIR','CARGO_BUILD_JOBS','RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','CFLAGS','CXXFLAGS','CL','_CL_','CMAKE','SONATA_CPU_SOURCE','SONATA_CPU_STAGE','SONATA_CPU_HOME','SONATA_CPU_VCVARS','SONATA_CPU_QA_FLAG')
$prior=@{}
foreach ($name in $names) { $prior[$name]=[Environment]::GetEnvironmentVariable($name,'Process') }
try {
    $buildHome=[Environment]::GetFolderPath('UserProfile')
    $forward=$buildHome.Replace('\','/')
    $env:TEMP=Join-Path $stagePath 'temp'; $env:TMP=$env:TEMP
    [IO.Directory]::CreateDirectory($env:TEMP) | Out-Null
    $env:CARGO_BUILD_JOBS=[string]$Jobs
    $env:CARGO_ENCODED_RUSTFLAGS=$null
    $env:CL=$null; $env:_CL_=$null
    if ($Component -in @('all','pocket')) { $env:CMAKE=(Resolve-Path -LiteralPath $CMake).Path }
    $remap="--remap-path-prefix=$buildHome=/source --remap-path-prefix=$forward=/source"
    $env:CFLAGS="/d1trimfile:$buildHome\"
    $env:CXXFLAGS=$env:CFLAGS
    $cargo=Join-Path $buildHome '.cargo\bin\cargo.exe'
    if ($Component -in @('all','probe')) {
        $env:SONATA_CPU_SOURCE=Join-Path $project 'thirdParty\sonata_cpu\cpu_probe.cpp'
        $env:SONATA_CPU_STAGE=Join-Path $stagePath 'probe'
        $env:SONATA_CPU_HOME=$buildHome
        $env:SONATA_CPU_QA_FLAG=$null
        $env:SONATA_CPU_VCVARS='C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
        [IO.Directory]::CreateDirectory($env:SONATA_CPU_STAGE) | Out-Null
        & (Join-Path $PSScriptRoot 'build_cpu_probe.cmd')
        if ($LASTEXITCODE) { throw 'CPU probe build failed' }
    }
    foreach ($kind in @('phonon','pocket')) {
        if ($Component -notin @('all',$kind)) { continue }
        $env:CARGO_TARGET_DIR=Join-Path $stagePath ($kind+'-target')
        $env:RUSTFLAGS="-C target-cpu=x86-64 $remap"
        $source=Join-Path $project 'thirdParty\Phonon'
        $extra=@('-p','ptts-ffi')
        if ($kind -eq 'pocket') {
            $source=Join-Path $project 'thirdParty\PocketTTS-rust\rust'
            $env:RUSTFLAGS="-C target-cpu=$CpuProfile $remap -C target-feature=+crt-static"
            $extra=@('--bin','pocket-tts')
        }
        Push-Location $source
        try {
            if (-not $TestsOnly) {
                & $cargo build --release --locked --offline --jobs $Jobs --target x86_64-pc-windows-msvc @extra
                if ($LASTEXITCODE) { throw "$kind $CpuProfile build failed" }
            }
            if ($RunRustTests -and $kind -eq 'pocket') {
                & $cargo test --release --locked --offline --jobs $Jobs --target x86_64-pc-windows-msvc --bin pocket-tts
                if ($LASTEXITCODE) { throw "Pocket $CpuProfile release tests failed" }
            }
            if ($RunTokenizerChecks -and $kind -eq 'pocket') {
                & $cargo test --release --locked --offline --jobs $Jobs --target x86_64-pc-windows-msvc --bin pocket-tts real_punctuation_boundaries -- --ignored --nocapture
                if ($LASTEXITCODE) { throw "Pocket $CpuProfile real-tokenizer checks failed" }
            }
        } finally { Pop-Location }
    }
    # Deliberately leave outputs in staging. Validate identity, privacy and
    # baseline execution before promoting any binary into the package source.
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$prior[$name],'Process') }
}
