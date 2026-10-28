param(
    [Parameter(Mandatory = $true)]
    [string] $Package
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$packagePath = (Resolve-Path -LiteralPath $Package).Path
$requiredPath = Join-Path $root "release-required-files.txt"

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($packagePath)
try {
    $files = @($archive.Entries | Where-Object { -not $_.FullName.EndsWith("/") })
    $names = @($files.FullName)
    $duplicates = @($files | Group-Object FullName | Where-Object Count -gt 1)
    if ($duplicates) {
        throw "Package contains duplicate paths: $($duplicates.Name -join ', ')"
    }
    $unsafe = @($files | Where-Object {
        $_.FullName -match '(^|/)\.\.(/|$)' -or [IO.Path]::IsPathRooted($_.FullName)
    })
    if ($unsafe) {
        throw "Package contains unsafe paths: $($unsafe.FullName -join ', ')"
    }
    $unwanted = @($names | Where-Object {
        $_ -match '(^|/)__pycache__/' -or
        $_ -match '(^|/)\.git(/|$)' -or
        $_ -match '\.nvda-addon$' -or
        ($_ -match '\.zip$' -and $_ -ne 'speechRuntime/python313.zip')
    })
    if ($unwanted) {
        throw "Package contains build artifacts: $($unwanted -join ', ')"
    }
    $required = @(Get-Content -LiteralPath $requiredPath | Where-Object { $_.Trim() })
    $missing = @($required | Where-Object { $names -notcontains $_ })
    if ($missing) {
        throw "Package is missing required release files: $($missing -join ', ')"
    }
    $manifestEntry = $archive.GetEntry("manifest.ini")
    $reader = [IO.StreamReader]::new($manifestEntry.Open())
    try {
        $manifest = $reader.ReadToEnd()
    } finally {
        $reader.Dispose()
    }
    $sourceManifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.ini') -Raw
    $expectedVersion = [regex]::Match($sourceManifest, '(?m)^version\s*=\s*([^\r\n]+)\s*$').Groups[1].Value.Trim()
    $packageVersion = [regex]::Match($manifest, '(?m)^version\s*=\s*([^\r\n]+)\s*$').Groups[1].Value.Trim()
    if (-not $expectedVersion -or $packageVersion -ne $expectedVersion) {
        throw "Package manifest version '$packageVersion' does not match source version '$expectedVersion'"
    }
    $buffer = New-Object byte[] (1024 * 1024)
    foreach ($entry in $files) {
        $stream = $entry.Open()
        try {
            while ($stream.Read($buffer, 0, $buffer.Length) -gt 0) {}
        } finally {
            $stream.Dispose()
        }
    }
} finally {
    $archive.Dispose()
}

$temporary = Join-Path ([IO.Path]::GetTempPath()) ("sonata-package-validation-" + [guid]::NewGuid().ToString("N"))
[IO.Directory]::CreateDirectory($temporary) | Out-Null
try {
    [IO.Compression.ZipFile]::ExtractToDirectory($packagePath, $temporary)
    $python = Join-Path $temporary "speechRuntime\python.exe"
    $importTest = @'
import os, sys
root = os.path.abspath(sys.argv[1])
sys.path[:0] = [os.path.join(root, "libs"), os.path.join(root, "synthDrivers", "sonata_sherpa", "lib")]
import encodings
import multiprocessing.connection
import numpy
import onnxruntime
import pycrfsuite
import regex
import sentencepiece
import soundfile
import _miniaudio
import importlib.util
starter_path = os.path.join(root, "globalPlugins", "sonata_sherpa_voice_manager", "pocket_starters.py")
spec = importlib.util.spec_from_file_location("validated_pocket_starters", starter_path)
starters = importlib.util.module_from_spec(spec)
spec.loader.exec_module(starters)
assert len(starters.inventory(root, True)) == 30
assert len(starters.inventory(root, False)) == 4
print("Sonata release dependency imports passed")
'@
    # Windows PowerShell 5 can split and requote a multiline -c argument.
    # Pass ASCII-safe Base64 instead so the embedded interpreter receives the
    # dependency check byte-for-byte.
    $encodedImportTest = [Convert]::ToBase64String(
        [Text.Encoding]::UTF8.GetBytes($importTest)
    )
    $bootstrap = "import base64;exec(base64.b64decode('$encodedImportTest'))"
    & $python -c $bootstrap $temporary
    if ($LASTEXITCODE -ne 0) {
        throw "Embedded runtime dependency import test failed"
    }
} finally {
    if ([IO.Directory]::Exists($temporary)) {
        [IO.Directory]::Delete($temporary, $true)
    }
}

$item = Get-Item -LiteralPath $packagePath
Write-Output "Validated $($files.Count) packaged files ($($item.Length) bytes)."
