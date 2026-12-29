[CmdletBinding()]
param([switch]$CheckUI)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$flags=@('/nologo','/warnaserror+','/codepage:65001','/platform:x64','/optimize+',"/reference:$fx\System.Xaml.dll","/reference:$fx\System.Web.Extensions.dll","/reference:$fx\WPF\WindowsBase.dll","/reference:$fx\WPF\PresentationCore.dll","/reference:$fx\WPF\PresentationFramework.dll","/resource:$root\ui\Home.xaml,Home.xaml","/win32manifest:$root\ui\Hub.manifest","/win32icon:$root\build\layers.ico")
$flags+=@("/resource:$root\ui\Gantry.xaml,Gantry.xaml","/resource:$root\ui\Enclosed.xaml,Enclosed.xaml")
$sources=@("$root\ui\Hub.cs")
if ($CheckUI) {
    $dest=Join-Path $root 'build\InspectHub.exe'
    $sources+="$root\tests\InspectHub.cs"
    $flags+=@('/target:exe','/main:InspectHub')
} else {
    $dest=Join-Path $root 'build\SlicerMCP.exe'
    $flags+='/target:winexe'
}
& "$fx\csc.exe" @flags "/out:$dest" @sources
if($LASTEXITCODE -ne 0){throw 'C# compilation failed'}
Write-Host "Built $dest"
