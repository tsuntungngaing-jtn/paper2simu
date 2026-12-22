"""Find the installed signed Windows CLI without relying on shell aliases."""
from pathlib import Path
import os
import subprocess

_DISCOVER = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$cli = @()
$desktop = @()
$pin = $env:P2S_CODEX_EXE
if ($pin) {
    if ($pin -notmatch '^[A-Za-z]:[\\/]') { exit 2 }
    $cli += $pin
} else {
    $cli += Join-Path $env:USERPROFILE '.local\bin\codex.exe'
    $prefixes = @($env:NPM_CONFIG_PREFIX, (Join-Path $env:APPDATA 'npm'))
    foreach ($dir in $env:PATH.Split(';')) {
        if ($dir -notmatch '^[A-Za-z]:[\\/]') { continue }
        if (Test-Path -LiteralPath (Join-Path $dir 'codex.cmd') -PathType Leaf -ErrorAction SilentlyContinue) { $prefixes += $dir }
    }
    foreach ($prefix in ($prefixes | Select-Object -Unique)) {
        if (!$prefix -or $prefix -notmatch '^[A-Za-z]:[\\/]') { continue }
        $base=Join-Path $prefix 'node_modules\@openai'
        foreach ($target in @('x86_64','aarch64')) {
            $arch=if ($target -eq 'x86_64') {'x64'} else {'arm64'}
            $leaf="vendor\$target-pc-windows-msvc\codex\codex.exe"
            foreach ($dir in @("codex-win32-$arch","codex\node_modules\@openai\codex-win32-$arch","codex")) {
                $cli += Join-Path (Join-Path $base $dir) "vendor\$target-pc-windows-msvc\bin\codex.exe"
                $cli += Join-Path (Join-Path $base $dir) $leaf
            }
        }
    }
    foreach ($path in (Get-Command codex.exe -All -CommandType Application -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)) {
        if ($path -match '\\WindowsApps\\|\\app\\resources\\') { $desktop += $path } else { $cli += $path }
    }
    try {
        foreach ($pkg in (Get-AppxPackage -Name OpenAI.Codex)) {
            $desktop += Join-Path $pkg.InstallLocation 'app\resources\codex.exe'
        }
    } catch {}
}
foreach ($exe in (($cli + $desktop) | Select-Object -Unique)) {
  if (!$exe -or $exe -match '[\\/]\.sandbox-bin[\\/]' -or !(Test-Path -LiteralPath $exe -PathType Leaf -ErrorAction SilentlyContinue)) { continue }
  try {
    $sig = Get-AuthenticodeSignature -LiteralPath $exe
    if ($sig.Status -eq 'Valid' -and $sig.SignerCertificate.Subject -match '^CN="?OpenAI (OpCo|LLC|Inc)[, ."]') {
      Write-Output $exe
      continue
    }
  } catch {}
}
exit 0
"""

def locate():
    if not os.environ.get("SystemRoot"):
        raise OSError("PowerShell system root unavailable")
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    env = os.environ.copy()
    env.pop("PSMODULEPATH", None)
    try:
        r = subprocess.run([str(shell),"-NoProfile","-NonInteractive","-Command",_DISCOVER],
                           env=env, capture_output=True, timeout=30, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except subprocess.TimeoutExpired as e:
        raise OSError("Codex signature check timed out") from e
    if r.returncode:
        raise OSError("PowerShell discovery failed: "+str(r.returncode))
    errors=[]
    chosen=os.environ.get("P2S_CODEX_EXE")
    for line in r.stdout.decode("utf8").splitlines():
        path=Path(line.strip())
        if not path.is_absolute() or path.parent.resolve()==Path.cwd().resolve() or not path.is_file():
            continue
        if chosen and Path(chosen)!=path:
            continue
        try:
            check=subprocess.run([str(path),"--version"],capture_output=True,timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except (OSError,subprocess.TimeoutExpired) as exc:
            errors.append((str(path),str(exc)))
            continue
        if not check.returncode and check.stdout.strip().startswith(b"codex-cli "):
            return str(path)
        errors.append((str(path),check.returncode))
    raise OSError("No runnable signed Codex CLI. Version checks: "+repr(errors))
