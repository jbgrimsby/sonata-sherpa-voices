param(
    [Parameter(Mandatory = $true)]
    [string] $OutputPath,
    [string] $PythonPath
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $root
try {
    if (-not $PythonPath) {
        $PythonPath = Join-Path $root "speechRuntime\python.exe"
    }
    $python = (Resolve-Path -LiteralPath $PythonPath).Path
    $identityTool = Join-Path $root "tools\build_identity.py"
    $status = @(git status --porcelain --untracked-files=all)
    if ($LASTEXITCODE -ne 0) {
        throw "Could not inspect the release repository"
    }
    if ($status) {
        throw "Release builds require a clean Git checkout. Commit or remove every change first."
    }
    $required = @(Get-Content -LiteralPath (Join-Path $root "release-required-files.txt") | Where-Object { $_.Trim() })
    foreach ($path in $required) {
        git ls-files --error-unmatch -- $path 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Required release file is not tracked by Git: $path"
        }
    }
    $destination = [IO.Path]::GetFullPath($OutputPath)
    $identityJson = & $python $identityTool preflight --root $root --output $destination --reserve
    if ($LASTEXITCODE -ne 0) {
        throw "Build identity preflight failed; no package was written"
    }
    $identity = ($identityJson -join "`n") | ConvertFrom-Json
    $parent = Split-Path -Parent $destination
    [IO.Directory]::CreateDirectory($parent) | Out-Null
    $staging = Join-Path $parent (".sonata-build-" + [guid]::NewGuid().ToString("N"))
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    try {
        $temporary = Join-Path $staging $identity.filename
        git archive --format=zip --output=$temporary $identity.source_commit
        if ($LASTEXITCODE -ne 0) {
            throw "Git could not create the release archive"
        }
        & (Join-Path $root "validate-package.ps1") -Package $temporary
        if ($LASTEXITCODE -ne 0) {
            throw "Release validation failed"
        }
        $receipt = Join-Path $root ("validation-records\builds\" + $identity.version + ".json")
        $recordJson = & $python $identityTool record --root $root --package $temporary --commit $identity.source_commit --receipt $receipt
        if ($LASTEXITCODE -ne 0) {
            throw "Final source/archive identity verification failed"
        }
        # Move refuses an existing destination, including a file created after
        # preflight. Never delete or overwrite the previous accepted artifact.
        [IO.File]::Move($temporary, $destination)
        Write-Output ($recordJson -join "`n")
        Write-Output "Package: $destination"
        Write-Output "Internal validation receipt: $receipt"
    } finally {
        # Only this invocation's newly-created staging directory is disposable.
        if ([IO.Directory]::Exists($staging)) {
            [IO.Directory]::Delete($staging, $true)
        }
    }
} finally {
    Pop-Location
}
