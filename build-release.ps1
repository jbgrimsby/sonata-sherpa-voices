param(
    [Parameter(Mandatory = $true)]
    [string] $OutputPath
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $root
try {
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
    $parent = Split-Path -Parent $destination
    [IO.Directory]::CreateDirectory($parent) | Out-Null
    $temporary = $destination + ".zip"
    if ([IO.File]::Exists($temporary)) {
        [IO.File]::Delete($temporary)
    }
    git archive --format=zip --output=$temporary HEAD
    if ($LASTEXITCODE -ne 0) {
        throw "Git could not create the release archive"
    }
    if ([IO.File]::Exists($destination)) {
        [IO.File]::Delete($destination)
    }
    [IO.File]::Move($temporary, $destination)
    & (Join-Path $root "validate-package.ps1") -Package $destination
    if ($LASTEXITCODE -ne 0) {
        throw "Release validation failed"
    }
} finally {
    Pop-Location
}
