[CmdletBinding()]
param([switch]$TestFixture,[switch]$Scenario)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=Split-Path -Parent $PSScriptRoot
$framework=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$kit=Get-ChildItem -LiteralPath (Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\UnionMetadata') -Directory |
    Where-Object { $_.Name -match '^10\.0\.[0-9]+\.0$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'Windows.winmd')) } |
    Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
if (-not $kit){throw 'Windows SDK metadata missing'}
$src=@(Get-ChildItem -LiteralPath "$root\adapters\bambu\desktop" -File -Filter '*.cs' | Sort-Object Name | ForEach-Object { $_.FullName })
$flags=@('/nologo','/warnaserror+','/codepage:65001','/platform:x64','/target:exe','/optimize+',"/reference:$framework\System.Web.Extensions.dll","/reference:$framework\System.Drawing.dll","/reference:$framework\System.Runtime.WindowsRuntime.dll","/reference:$framework\System.Runtime.InteropServices.WindowsRuntime.dll","/reference:$framework\System.Runtime.dll","/reference:$($kit.FullName)\Windows.winmd")
if($Scenario){
    $dir=Join-Path $root 'build\fixture'
    $out=Join-Path $dir 'ScenarioTest.exe'
    $src+="$root\tests\desktop\Scenario.cs"
    $flags+='/main:ScenarioTest'
    $flags+="/reference:$framework\System.Windows.Forms.dll"
}elseif($TestFixture){
    $dir=Join-Path $root 'build\fixture'
    $out=Join-Path $dir 'LogicCheck.exe'
    $src+="$root\tests\desktop\LogicCheck.cs"
    $flags+='/main:LogicCheck'
}else{
    $dir=Join-Path $root 'build\desktop'
    $out=Join-Path $dir 'BambuStudioDesktop.exe'
    if(Test-Path -LiteralPath "$root\build\layers.ico"){$flags+="/win32icon:$root\build\layers.ico"}
}
[void](New-Item -ItemType Directory -Path $dir -Force)
& "$framework\csc.exe" @flags "/out:$out" @src
if($LASTEXITCODE -or -not (Test-Path -LiteralPath $out)){throw 'Build desktop adapter failed'}
Write-Host "Built $out"
