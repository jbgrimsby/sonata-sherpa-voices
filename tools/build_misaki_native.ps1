param(
    [Parameter(Mandatory=$true)][string] $MisakiSource,
    [Parameter(Mandatory=$true)][string] $Stage
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$source=(Resolve-Path -LiteralPath $MisakiSource).Path
$revision=git -C $source rev-parse HEAD
if($LASTEXITCODE -ne 0 -or $revision -ne 'beb91a9f06ebe5e25e595b5a3c990ee616ad75e5') { throw 'Wrong MisakiSharp revision' }
if(git -C $source status --porcelain) { throw 'MisakiSharp source must be clean' }
if(Test-Path -LiteralPath $Stage) { throw 'Use a fresh build stage' }
$python=Join-Path $root 'speechRuntime/python.exe'
& $python (Join-Path $root 'tools/storage_preflight.py') --destination $Stage --peak-bytes 1000000000 --system-temp-peak-bytes 200000000
if($LASTEXITCODE -ne 0) { throw 'Build storage admission failed' }
$build=[IO.Path]::GetFullPath($Stage)
[IO.Directory]::CreateDirectory($build)|Out-Null
$project=Join-Path $root 'thirdParty/MisakiSharpNative/NativeMisaki.csproj'
$dotnet=Join-Path $env:ProgramFiles 'dotnet/dotnet.exe'
$arguments=@('publish',$project,'-c','Release','-r','win-x64','-m:1','--self-contained','true',
    '--artifacts-path',(Join-Path $build 'artifacts'),'-o',(Join-Path $build 'native'),
    "-p:MisakiProject=$(Join-Path $source 'MisakiSharp.csproj')",'-p:DebugSymbols=false',
    '-p:DebugType=none',"-p:PathMap=$root=/_/Sonata",'-p:NuGetAudit=false')
& $dotnet @arguments 2>&1 | Tee-Object -FilePath (Join-Path $build 'build.log')
if($LASTEXITCODE -ne 0) { throw 'Native Misaki build failed' }
$dll=Join-Path $build 'native/sonata-misaki.dll'
if(-not (Test-Path -LiteralPath $dll)) { throw 'Native DLL missing' }
$record=[ordered]@{scope='Tracked wrapper plus pinned source; no live installation or publication';
    sourceRevision=$revision;wrapperSHA256=(Get-FileHash -LiteralPath (Join-Path $root 'thirdParty/MisakiSharpNative/Exports.cs')).Hash.ToLowerInvariant();
    projectSHA256=(Get-FileHash -LiteralPath $project).Hash.ToLowerInvariant();
    output=$dll;sha256=(Get-FileHash -LiteralPath $dll).Hash.ToLowerInvariant();bytes=(Get-Item -LiteralPath $dll).Length;
    arguments=$arguments;buildLog=(Join-Path $build 'build.log');publication='none'}
$record|ConvertTo-Json -Depth 5|Set-Content -LiteralPath (Join-Path $build 'build.json') -Encoding utf8
$record|ConvertTo-Json -Depth 5
