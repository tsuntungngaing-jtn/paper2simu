param([string]$Python = "python", [string]$PC10CandidateDir = "", [string]$StrictManifestRoot = "", [string]$StrictSiteRequest = "", [string]$StrictSiteRequestSha256 = "")
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if ($PC10CandidateDir) {
    if ($StrictManifestRoot -or $StrictSiteRequest -or $StrictSiteRequestSha256) { throw "Isolated candidate installation cannot register production site state." }
    if (-not [System.IO.Path]::IsPathRooted($PC10CandidateDir)) {
        throw "Specify a new absolute candidate directory."
    }
    $Target = [System.IO.Path]::GetFullPath($PC10CandidateDir)
    if (Test-Path -LiteralPath $Target) { throw "Candidate directory already exists; no overwrite." }
    $CandidateVenv = Join-Path $Target "venv"
    & $Python -m venv $CandidateVenv
    if ($LASTEXITCODE -ne 0) { throw "Candidate venv creation failed." }
    $CandidatePython = Join-Path $CandidateVenv "Scripts\python.exe"
    & $CandidatePython -m pip install "${RepoRoot}[isolated]"
    if ($LASTEXITCODE -ne 0) { throw "Candidate dependency installation failed." }
    & $CandidatePython -m pip check
    if ($LASTEXITCODE -ne 0) { throw "Candidate dependency check failed." }
    & $CandidatePython -I -m server.pc10_preflight --require-discovery --skill (Join-Path $RepoRoot "paper2simu\SKILL.md")
    if ($LASTEXITCODE -ne 0) { throw "Candidate diagnostic failed." }
    Write-Host "Candidate installed; no production cutover, elevation, license checkout or native solve."
    return
}
if ([bool]$StrictSiteRequest -ne [bool]$StrictSiteRequestSha256) { throw "Strict site request and SHA-256 must be supplied together." }
if ($StrictManifestRoot -and $StrictSiteRequest) { throw "Choose one strict site registration mode." }
Push-Location -LiteralPath $RepoRoot
try {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python venv creation failed. Install Python 3.10+ first." }
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    $Extras = if ($StrictSiteRequest -or $StrictManifestRoot) { ".[test,isolated]" } else { ".[test]" }
    & $VenvPython -m pip install -e $Extras
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
    & $VenvPython -m server.main doctor
    if ($LASTEXITCODE -ne 0) { throw "Doctor failed." }
    if ($StrictSiteRequest) {
        & $VenvPython -I -m server.ua_site_provision --request $StrictSiteRequest --sha256 $StrictSiteRequestSha256
        if ($LASTEXITCODE -ne 0) { throw "Strict site services registration failed." }
    } elseif ($StrictManifestRoot) {
        & $VenvPython -I -m server.ua_host_entry --register-site-locator $StrictManifestRoot
        if ($LASTEXITCODE -ne 0) { throw "Strict site locator registration failed." }
    }
    Write-Host "MCP runtime installed. This does not verify skill-list visibility. Follow docs/connectors.md to install the skill into a client-discoverable directory and configure its connector."
    Write-Host "Keep this repository in place: editable install uses its bundled vendor source and cases."
} finally { Pop-Location }
