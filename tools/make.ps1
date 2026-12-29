[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Python,
    [string]$Compiler=(Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    [switch]$WithVerification
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$Python=(Resolve-Path -LiteralPath $Python).Path
$Compiler=(Resolve-Path -LiteralPath $Compiler).Path
$env:PYTHONUTF8='1'
Push-Location $root
try{
    if(Test-Path -LiteralPath '.\build\runtime'){
        throw '请在新的源码副本中构建，原产物将保留。'
    }
    New-Item -ItemType Directory -Path '.\build' -Force | Out-Null
    & "$root\tools\freeze.ps1" -Python $Python
    & "$root\tools\compile.ps1"
    & $Python "$root\tools\stage.py"
    if($LASTEXITCODE){throw '生成安装清单失败'}
    & $Compiler /Q "$root\setup.iss"
    if($LASTEXITCODE){throw '编译安装包失败'}
    if($WithVerification){
        & $Compiler /Q /DQA "$root\setup.iss"
        if($LASTEXITCODE){throw '编译验证包失败'}
        & "$root\tools\compile.ps1" -CheckUI
        & "$root\build\InspectHub.exe"
        if($LASTEXITCODE){throw '工作台渲染失败'}
        & "$root\tools\build_fixture.ps1"
        & "$root\tools\build_bb.ps1" -Scenario
        & "$root\tools\build_bb.ps1" -TestFixture
        & "$root\build\fixture\LogicCheck.exe"
        if($LASTEXITCODE){throw '识别逻辑检查失败'}
        & $Python "$root\tools\test_desktop_fixture.py"
        if($LASTEXITCODE){throw '拓竹模拟测试失败'}
        $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
        $scratch=Join-Path $root ('build\tests-'+[guid]::NewGuid().ToString('N'))
        & $Python -m pytest -q --rootdir . --basetemp $scratch --tb=short tests
        if($LASTEXITCODE){throw '集成检查失败'}
    }
    Get-ChildItem -LiteralPath .\dist -Filter '*.exe' -File | Get-FileHash -Algorithm SHA256
}finally{Pop-Location}
