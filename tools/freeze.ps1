[CmdletBinding()]
param([string]$Python='python.exe',[string]$Destination='runtime',[switch]$Plugin)
$entry=if($Plugin){'src\plugin_entry.py'}else{'src\bridge.py'}
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
if($Destination -notmatch '^runtime[a-zA-Z0-9_-]*$'){throw 'Invalid output folder'}
Push-Location $root
try{
    if(Test-Path -LiteralPath "$root\build\$Destination\SlicerBridge"){throw 'Choose a fresh runtime destination'}
    & "$root\tools\icon.ps1"
    & "$root\tools\build_ac.ps1"
    & "$root\tools\build_bb.ps1"
    & $Python "$root\tools\modules.py"
    if($LASTEXITCODE){throw 'Module validation failed'}
    & $Python "$root\tools\licenses.py"
    if($LASTEXITCODE){throw 'Dependency check failed'}
    $hidden=@()
    foreach($m in Get-Content -LiteralPath "$root\build\imports.txt"){
        $hidden+=("--hidden-import="+$m)
    }
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $root 'build\freeze-cache'
    & $Python -m PyInstaller --log-level WARN --onedir --console --hide-console hide-early --noupx --name SlicerBridge --icon "$root\build\layers.ico" --version-file "$root\tools\version.txt" --distpath "build\$Destination" --workpath "build\freezer-$Destination" --specpath build --paths src --paths build --collect-data jsonschema_specifications --collect-data jsonschema --copy-metadata mcp --hidden-import anyio._backends._asyncio --exclude-module pytest --exclude-module IPython --exclude-module numpy --exclude-module matplotlib --exclude-module test --exclude-module tkinter @hidden $entry
    if($LASTEXITCODE){throw 'Unable to freeze the bridge'}
    Write-Host "Built $Destination"
} finally {Pop-Location}
