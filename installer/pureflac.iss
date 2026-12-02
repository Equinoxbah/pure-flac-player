; ============================================================================
;  PureFLAC / FLAC播放器 —— Inno Setup 安装脚本
;
;  产物：dist\installer\PureFLAC-Setup-<版本>.exe（单个安装包）
;
;  构建： tools\build_installer.bat
;  或：   "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" installer\pureflac.iss
; ============================================================================

#define AppName        "FLAC播放器"
#define AppNameEn      "PureFLAC"
#define AppVersion     "1.0.0"
#define AppPublisher   "Equinoxbah"
#define AppURL         "https://github.com/Equinoxbah/pure-flac-player"
#define AppExeName     "FLAC Player.exe"
#define BuildDir       "..\dist\FLAC Player"

[Setup]
AppId={{8F3C2A14-7B6D-4E59-9C21-5A8D3F0B6E42}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppNameEn} Setup

; 默认装到 用户目录\flac-player：普通用户权限即可，不弹 UAC
DefaultDirName={localappdata}\flac-player
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

; 单文件安装包
OutputDir=..\dist\installer
OutputBaseFilename=PureFLAC-Setup-{#AppVersion}
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

; 关闭正在运行的程序，避免卸载/升级时文件占用
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "cn"; MessagesFile: "ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";    Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce
Name: "quicklaunchicon";Description: "创建快速启动栏图标"; GroupDescription: "附加任务："; Flags: unchecked
Name: "fileassoc";      Description: "关联 FLAC 等音频文件（右键可「用 FLAC播放器 打开」）"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
; 程序本体（PyInstaller onedir 全部内容）
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}";        Filename: "{app}\{#AppExeName}"
Name: "{group}\卸载 {#AppName}";   Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}";  Filename: "{app}\{#AppExeName}"; Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: quicklaunchicon

[Registry]
; 说明：Inno Setup 会自动写入
;   HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{AppId}_is1
; 其中已包含 DisplayName / DisplayVersion / Publisher / DisplayIcon /
; InstallLocation / UninstallString / NoModify / NoRepair，
; 「设置 → 应用 → 已安装的应用」里会自动出现带图标的条目，无需再手写。

; ---- 文件关联（可选任务；HKCU，无需管理员）----
Root: HKCU; Subkey: "Software\Classes\FLACPlayer.Audio"; ValueType: string; ValueName: ""; ValueData: "FLAC 音频文件"; Flags: uninsdeletekey; Tasks: fileassoc
Root: HKCU; Subkey: "Software\Classes\FLACPlayer.Audio\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExeName},0"; Tasks: fileassoc
Root: HKCU; Subkey: "Software\Classes\FLACPlayer.Audio\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%1"""; Tasks: fileassoc
Root: HKCU; Subkey: "Software\Classes\.flac\OpenWithProgids"; ValueType: string; ValueName: "FLACPlayer.Audio"; ValueData: ""; Flags: uninsdeletevalue; Tasks: fileassoc
; 注意：uninsdeletekey 必须放在最顶层键上，否则卸载后会留下 shell\open 这类空壳键
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExeName}"; ValueType: none; Flags: uninsdeletekey; Tasks: fileassoc
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExeName}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%1"""; Tasks: fileassoc

[Run]
Filename: "{app}\{#AppExeName}"; Description: "立即运行 {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\installed.txt"
Type: files; Name: "{app}\keepdata.flag"

[Code]
var
  DataPage: TInputOptionWizardPage;

procedure InitializeWizard();
begin
  DataPage := CreateInputOptionPage(wpSelectTasks,
    '个人数据', '曲库与播放记录',
    '曲库目录（Default track）、播放进度与歌词缓存保存在本机。' + #13#10 +
    '卸载时如何处理这些数据？',
    True, False);
  DataPage.Add('保留曲库与播放记录（推荐，重装后继续使用）');
  DataPage.Add('卸载时一并删除曲库与播放记录');
  DataPage.SelectedValueIndex := 0;
end;

function KeepData: Boolean;
begin
  Result := DataPage.SelectedValueIndex = 0;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  S: String;
begin
  if CurStep = ssPostInstall then
  begin
    { 记录安装位置，供程序内部注册文件关联时定位 exe }
    S := ExpandConstant('{app}\{#AppExeName}');
    SaveStringToFile(ExpandConstant('{app}\installed.txt'), S, False);
    if KeepData then
      SaveStringToFile(ExpandConstant('{app}\keepdata.flag'), 'keep', False);

    { 清理旧版（E:\music 时代的 LFACPlayer.Audio）遗留，避免指向不存在的 exe }
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\LFACPlayer.Audio');
    RegDeleteValue(HKCU, 'Software\Classes\.flac\OpenWithProgids', 'LFACPlayer.Audio');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    if not FileExists(ExpandConstant('{app}\keepdata.flag')) then
    begin
      DelTree(ExpandConstant('{app}\Default track'), True, True, True);
      DelTree(ExpandConstant('{userappdata}\FlacPlayer'), True, True, True);
    end;
  end;
end;
