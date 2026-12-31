[CmdletBinding()]
param(
    [switch]$Rebuild,
    [switch]$Verify,
    [switch]$NoOpen
)

$ErrorActionPreference = 'Stop'
$viewer = Join-Path $PSScriptRoot 'standalone/CutWitness.html'
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Verify) {
        $localCli = Join-Path $PSScriptRoot '.venv/Scripts/cutwitness.exe'
        $cli = if (Test-Path -LiteralPath $localCli) { $localCli } else { 'cutwitness' }
        & $cli bench-cpu --check --verify-minima
        if ($LASTEXITCODE) { throw 'CPU evidence did not verify' }
        & $cli bench-llm --check --pilot
        if ($LASTEXITCODE) { throw 'Pilot archive did not verify' }
        & $cli bench-llm --check
        if ($LASTEXITCODE) { throw 'LLM archive did not verify' }
        & $cli bench-v2 --check
        if ($LASTEXITCODE) { throw 'Study v2 archives did not verify' }
        & $cli bench-v3 --check
        if ($LASTEXITCODE) { throw 'Study v3 archives did not verify' }
        & $cli bench-v4 --check
        if ($LASTEXITCODE) { throw 'Study v4 archives did not verify' }
        & $cli export-demo --check
        if ($LASTEXITCODE) { throw 'Viewer data did not verify' }
    }
    if ($Rebuild) {
        npm --prefix frontend ci
        if ($LASTEXITCODE) { throw 'npm ci failed' }
        foreach ($target in @('typecheck', 'build', 'build:offline')) {
            npm --prefix frontend run $target
            if ($LASTEXITCODE) { throw "Failed to run $target" }
        }
    }
    if (-not (Test-Path -LiteralPath $viewer -PathType Leaf)) {
        throw 'Missing standalone/CutWitness.html. Run start_local.ps1 -Rebuild.'
    }
    Write-Output $viewer
    if (-not $NoOpen) { Invoke-Item -LiteralPath $viewer }
}
finally {
    Pop-Location
}
