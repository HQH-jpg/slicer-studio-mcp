[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$python=(Resolve-Path -LiteralPath $Python).Path
if(Test-Path -LiteralPath "$root\build"){throw 'Use a new source directory with no build folder.'}
New-Item -ItemType Directory -Path "$root\build" | Out-Null
& "$root\tools\freeze.ps1" -Python $python -Plugin
$exe=Join-Path $root 'build\runtime\SlicerBridge\SlicerBridge.exe'
(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() |
    Set-Content -LiteralPath "$root\build\plugin-bridge.sha256" -Encoding Ascii
& $python "$root\tools\pack_codex.py"
if($LASTEXITCODE){throw 'Plugin packaging failed'}
