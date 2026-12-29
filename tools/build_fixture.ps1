$ErrorActionPreference='Stop'
$framework=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$project=Split-Path -Parent $PSScriptRoot
$bin=Join-Path $project 'build\local-fixture'
New-Item -ItemType Directory -Path $bin -Force | Out-Null
& "$framework\csc.exe" /nologo /warnaserror+ /codepage:65001 /platform:x64 /target:exe /main:DialogFixture /optimize+ "/out:$bin\SlicerNextDesktop.exe" "/reference:$framework\WPF\UIAutomationClient.dll" "/reference:$framework\WPF\UIAutomationTypes.dll" "/reference:$framework\WPF\UIAutomationProvider.dll" "/reference:$framework\WPF\WindowsBase.dll" "/reference:$framework\WPF\PresentationCore.dll" "/reference:$framework\WPF\PresentationFramework.dll" "/reference:$framework\System.Xaml.dll" "/reference:$framework\System.Web.Extensions.dll" "$project\adapters\anycubic\desktop\SlicerNextDesktop.cs" "$project\adapters\anycubic\desktop\SlicerNextWorkbench.cs" "$project\tests\DialogFixture.cs"
if ($LASTEXITCODE -ne 0) { throw 'Could not compile local desktop fixture' }
