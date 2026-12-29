#define Version "2.1.1"
#ifdef QA
  #define ProductId "6E87C7B2-6DD9-4461-94E3-B1F8756E406D"
  #define FolderName "SlicerStudioTestV2"
  #define GroupName "切片 MCP 验证环境"
#else
  #define ProductId "CD977398-484C-43AD-9B6B-07E72D97A740"
  #define FolderName "SlicerMCPSuite"
  #define GroupName "切片 MCP"
#endif

[Setup]
AppId={{{#ProductId}}
AppName={#GroupName}
AppVerName={#GroupName} {#Version} · Anycubic 与 Bambu
AppVersion={#Version}
AppPublisher=切片 MCP 本地扩展
VersionInfoDescription=切片 MCP 工作台 · 双品牌统一接入
VersionInfoProductName=Slicer Studio MCP
VersionInfoVersion={#Version}.0
DefaultDirName={localappdata}\Programs\{#FolderName}
DefaultGroupName={#GroupName}
DisableWelcomePage=yes
DisableProgramGroupPage=yes
DisableDirPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
#ifdef QA
OutputDir=build\qa-installer
OutputBaseFilename=Slicer-Studio-QA
#else
OutputDir=dist
OutputBaseFilename=Slicer-Studio-MCP-Setup-{#Version}-x64
#endif
SetupIconFile=build\layers.ico
WizardSmallImageFile=build\wizard.bmp
UninstallDisplayIcon={app}\SlicerMCP.exe
UninstallDisplayName={#GroupName} · 工作台与统一服务
WizardStyle=modern
WizardSizePercent=112
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
RestartApplications=no
ShowLanguageDialog=no
ShowComponentSizes=no
ExtraDiskSpaceRequired=40894464
UsePreviousSetupType=yes
UsePreviousTasks=yes
UsePreviousAppDir=yes
SetupMutex=SlicerMCPSuiteSetup_CD977398
UninstallLogMode=append

[Languages]
Name: "chinesesimp"; MessagesFile: "vendor\ChineseSimplified.isl"

[Messages]
WizardSelectComponents=选择要接入的切片器
SelectComponentsDesc=使用一个 MCP 服务管理两套官方切片器。
SelectComponentsLabel2=可以单独勾选一个品牌，也可以同时安装两个。
ComponentsDiskSpaceMBLabel=建议预留 [mb] MB 的可用空间。
WizardSelectTasks=接入与快捷方式
SelectTasksDesc=选择是否将统一服务接入本机 Codex。
SelectTasksLabel2=将保留标准旧接入的还原信息。自定义的同名配置不会被覆盖。更改在新会话中生效。
ReadyLabel1=请核对勾选的品牌。安装过程不会连接打印机。
FinishedHeadingLabel=切片 MCP 工作台已安装
FinishedLabel=打开工作台，检查官方程序与本机接入状态。请在 Codex 新会话中加载工具。
FinishedLabelNoIcons=可从安装目录运行 SlicerMCP.exe 打开工作台。

[Types]
Name: "full"; Description: "同时安装两个品牌"
Name: "custom"; Description: "自定义选择"; Flags: iscustom

[Components]
Name: "anycubic"; Description: "Anycubic Slicer Next     ·     Kobra 系列"; Types: full; ExtraDiskSpaceRequired: 196608; Flags: disablenouninstallwarning
Name: "bambu"; Description: "Bambu Studio     ·     拓竹"; Types: full; ExtraDiskSpaceRequired: 196608; Flags: disablenouninstallwarning

[Tasks]
Name: "codex"; Description: "将 slicer_studio 接入 Codex"; GroupDescription: "本机配置"
Name: "desktopicon"; Description: "在桌面创建「切片 MCP 工作台」快捷方式"; GroupDescription: "快捷方式"

[Files]
Source: "build\SlicerMCP.exe"; DestDir: "{app}"; Flags: replacesameversion
Source: "build\layers.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\使用说明.html"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\给AI的操作指南.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\打印项目管理.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\模板\打印项目台账模板.md"; DestDir: "{app}\模板"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "PRIVACY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "vendor\translation-LICENSE.txt"; DestDir: "{app}\第三方许可"; Flags: ignoreversion
#include "build\payload-files.iss"

[Icons]
Name: "{group}\切片 MCP 工作台"; Filename: "{app}\SlicerMCP.exe"; WorkingDir: "{app}"; IconFilename: "{app}\layers.ico"
Name: "{group}\使用说明"; Filename: "{app}\使用说明.html"
Name: "{group}\给 AI 的操作指南"; Filename: "{sys}\notepad.exe"; Parameters: """{app}\给AI的操作指南.md"""
Name: "{group}\打印项目管理"; Filename: "{sys}\notepad.exe"; Parameters: """{app}\打印项目管理.md"""
Name: "{group}\卸载切片 MCP"; Filename: "{uninstallexe}"
Name: "{userdesktop}\切片 MCP 工作台"; Filename: "{app}\SlicerMCP.exe"; WorkingDir: "{app}"; IconFilename: "{app}\layers.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\SlicerMCP.exe"; Description: "打开切片 MCP 工作台"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\engine\{#Version}\SlicerBridge.exe"; Parameters: "--unregister-codex"; WorkingDir: "{app}\engine\{#Version}"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "RemoveSlicerStudioV2"

[Code]
var
  Info: TNewStaticText;
  Issues: Boolean;

function ChangedFile(const SHA256: String): Boolean;
var
  Target: String;
begin
  Result := True;
  Target := ExpandConstant(CurrentFileName);
  if FileExists(Target) then begin
    try
      Result := CompareText(GetSHA256OfFile(Target),SHA256) <> 0;
    except
      Log('Unable to compare existing file.');
    end;
  end;
end;

function NeedsAdapter(Name: String): Boolean;
begin
  Result := WizardIsComponentSelected(Name) or
    FileExists(ExpandConstant('{app}\engine\modules\') + Name + '.zip') or
    FileExists(ExpandConstant('{app}\engine\2.1.0\modules\') + Name + '.zip') or
    FileExists(ExpandConstant('{app}\engine\{#Version}\modules\') + Name + '.zip');
end;

function HasBrand: Boolean;
begin
  Result := WizardIsComponentSelected('anycubic') or WizardIsComponentSelected('bambu');
end;

function InitializeSetup(): Boolean;
begin
  Result := IsDotNetInstalled(net48, 0);
  if not Result then SuppressibleMsgBox('请先安装 .NET Framework 4.8 或更高版本。', mbError, MB_OK, IDOK);
end;

procedure InitializeWizard();
begin
  WizardForm.ComponentsList.Height := ScaleY(78);
  Info := TNewStaticText.Create(WizardForm);
  Info.Parent := WizardForm.SelectComponentsPage;
  Info.Left := WizardForm.ComponentsList.Left;
  Info.Top := WizardForm.ComponentsList.Top + WizardForm.ComponentsList.Height + ScaleY(12);
  Info.Width := WizardForm.ComponentsList.Width;
  Info.AutoSize := False;
  Info.Height := ScaleY(103);
  Info.WordWrap := True;
  Info.Caption := '工作台、AI 操作指南、打印项目管理和台账模板一并安装。' + #13#10#13#10 +
    '请另行安装官方切片器。后台发送需要已登录的官方客户端。' + #13#10 +
    '重新运行可补装组件，取消勾选会保留已装品牌。';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectComponents) and not HasBrand then begin
    Result := False;
    SuppressibleMsgBox('请至少勾选一个品牌。',mbInformation,MB_OK,IDOK);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Dest, OwnedDir: String;
  FileInfo: TFindRec;
begin
  Result := '';
  if not HasBrand then begin
    Result := '请至少勾选一个品牌。';
    Exit;
  end;
  Dest := ExpandConstant('{app}');
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#ProductId}}_is1','InstallLocation',OwnedDir) then begin
    if CompareText(RemoveBackslashUnlessRoot(Dest),RemoveBackslashUnlessRoot(OwnedDir)) <> 0 then
      Result := '工作台已安装，请沿用原安装目录。';
    Exit;
  end;
  if DirExists(Dest) then begin
    if FindFirst(Dest+'\*',FileInfo) then begin
      try
        repeat
          if (FileInfo.Name <> '.') and (FileInfo.Name <> '..') then begin
            Result := '目标目录已有其他文件，请使用空目录。';
            Break;
          end;
        until not FindNext(FileInfo);
      finally
        FindClose(FileInfo);
      end;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ExitCode: Integer;
  Folder: String;
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('codex') then begin
    Folder := ExpandConstant('{app}\engine\{#Version}');
    Issues := not Exec(Folder+'\SlicerBridge.exe', '--register-codex', Folder, SW_HIDE, ewWaitUntilTerminated, ExitCode);
    if ExitCode <> 0 then Issues := True;
    if Issues then begin
      Log('Existing configuration was preserved.');
      SuppressibleMsgBox('工作台已安装，统一服务未写入。请在“接入设置”核对原配置。',mbInformation,MB_OK,IDOK);
    end;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if WizardSilent and Issues then Result := 10 else Result := 0;
end;
