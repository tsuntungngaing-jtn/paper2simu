param([string]$Python = "python", [string]$PC10CandidateDir = "", [switch]$WithMcp, [string]$ComsolRoot = "")
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if ($PC10CandidateDir) {
    if (-not [System.IO.Path]::IsPathRooted($PC10CandidateDir)) {
        throw "Specify a new absolute candidate directory."
    }
    $Target = [System.IO.Path]::GetFullPath($PC10CandidateDir)
    if (Test-Path -LiteralPath $Target) { throw "Candidate directory already exists; no overwrite." }
    $CandidateVenv = Join-Path $Target "venv"
    & $Python -m venv $CandidateVenv
    if ($LASTEXITCODE -ne 0) { throw "Candidate venv creation failed." }
    $CandidatePython = Join-Path $CandidateVenv "Scripts\python.exe"
    & $CandidatePython -m pip install "${RepoRoot}[isolated,mph]"
    if ($LASTEXITCODE -ne 0) { throw "Candidate dependency installation failed." }
    & $CandidatePython -m pip check
    if ($LASTEXITCODE -ne 0) { throw "Candidate dependency check failed." }
    & $CandidatePython -I -m server.pc10_preflight --require-discovery --skill (Join-Path $RepoRoot "paper2simu\SKILL.md")
    if ($LASTEXITCODE -ne 0) { throw "Candidate diagnostic failed." }
    Write-Host "Candidate installed; no production cutover, elevation, license checkout or native solve."
    return
}
Push-Location -LiteralPath $RepoRoot
try {
    if (Test-Path -LiteralPath ".venv") { throw "Use a fresh checkout to preserve the existing environment." }
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python venv creation failed. Install Python 3.10+ first." }
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    $Dependencies = if ($WithMcp) { ".[isolated,mcp]" } else { ".[isolated]" }
    & $VenvPython -m pip install -e $Dependencies
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw "Dependency check failed." }
    if ($ComsolRoot) {
        & $VenvPython -m server.cli native check $ComsolRoot
        if ($LASTEXITCODE -ne 0) { throw "COMSOL Java check failed." }
    }
    if ($WithMcp) {
        & $VenvPython -m server.main doctor
        if ($LASTEXITCODE -ne 0) { throw "Optional MCP doctor failed." }
    }
    Write-Host "Keep the editable checkout. No solver was started. See docs/comsol-editable-native.md."
} finally { Pop-Location }
