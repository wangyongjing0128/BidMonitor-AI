; BidMonitor Desktop: per-user onedir delivery. No administrative override is offered.
#define AppName "BidMonitor Desktop"
[Setup]
#ifdef SignToolName
SignTool={#SignToolName}
SignedUninstaller=yes
#endif
AppId={{B7A4A0F5-72B4-4D5B-9F65-8D8E14A0C001}
AppName={#AppName}
AppVersion={#DisplayVersion}
AppVerName={#AppName} {#DisplayVersion}
AppPublisher=BidMonitor
VersionInfoVersion={#FileVersion}
VersionInfoTextVersion={#DisplayVersion}
VersionInfoDescription=BidMonitor Desktop {#DisplayVersion} ({#ReleaseChannel})
DefaultDirName={localappdata}\Programs\BidMonitor\Desktop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
CreateUninstallRegKey=yes
UninstallDisplayName={#AppName} {#DisplayVersion}
UninstallDisplayIcon={app}\BidMonitorDesktop.exe

[Files]
; The public build command audits this exact onedir before ISCC is invoked.
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#RepositoryRoot}\apps\desktop\packaging\installed.marker"; DestDir: "{app}"; DestName: ".bidmonitor-installed"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\BidMonitor Desktop"; Filename: "{app}\BidMonitorDesktop.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\BidMonitorDesktop.exe"; Description: "启动 BidMonitor Desktop"; Flags: nowait postinstall skipifsilent unchecked runascurrentuser

[Code]
function SelectedDataHome: String;
var
  OverrideHome: String;
  LocalData: String;
begin
  OverrideHome := GetEnv('BIDMONITOR_DESKTOP_HOME');
  if OverrideHome <> '' then
    Result := OverrideHome
  else
  begin
    LocalData := GetEnv('LOCALAPPDATA');
    if LocalData = '' then
      LocalData := ExpandConstant('{localappdata}');
    Result := AddBackslash(LocalData) + 'BidMonitor\Desktop';
  end;
end;

function ExistingDataPresent: Boolean;
var
  DataHome: String;
  AppHome: String;
begin
  DataHome := AddBackslash(SelectedDataHome);
  AppHome := AddBackslash(ExpandConstant('{app}'));
  Result :=
    FileExists(DataHome + 'user_config.json') or
    FileExists(DataHome + 'config\config.yaml') or
    FileExists(DataHome + 'data\bids.db') or
    FileExists(AppHome + 'original_desktop\user_config.json') or
    FileExists(AppHome + 'original_desktop\config\config.yaml') or
    FileExists(AppHome + 'original_desktop\data\bids.db') or
    FileExists(AppHome + 'runtime\desktop\user_config.json') or
    FileExists(AppHome + 'runtime\desktop\config\config.yaml') or
    FileExists(AppHome + 'runtime\desktop\data\bids.db');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExistingExecutable: String;
  ReceiptFile: String;
  BackupFile: String;
  BackupStatus: String;
  ResultCode: Integer;
begin
  NeedsRestart := False;
  Result := '';
  ExistingExecutable := ExpandConstant('{app}\BidMonitorDesktop.exe');
  if not FileExists(ExistingExecutable) then
    exit;

  ResultCode := 0;
  ReceiptFile := ExpandConstant('{tmp}\bidmonitor-upgrade-result.ini');
  if FileExists(ReceiptFile) then
    DeleteFile(ReceiptFile);
  if not Exec(ExistingExecutable,
              '--prepare-upgrade --target-installed --upgrade-receipt "' + ReceiptFile + '"', ExpandConstant('{app}'),
              SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Result := '无法运行现有桌面版完成升级前备份。程序文件尚未替换，安装已停止。' +
              '请关闭旧程序后重试，或先使用“数据管理”创建并验证备份。';
    exit;
  end;
  if ResultCode <> 0 then
  begin
    Result := '升级前备份或旧数据迁移未通过验证，安装已停止且程序文件尚未替换。' +
              '请根据旧应用诊断排除故障后重试；现有数据不会被静默删除。';
    exit;
  end;

  if not FileExists(ReceiptFile) then
  begin
    Result := '现有应用没有发布升级回执。为避免猜测备份位置，安装已停止。';
    exit;
  end;
  BackupStatus := GetIniString('upgrade', 'status', '', ReceiptFile);
  BackupFile := GetIniString('upgrade', 'backup_file', '', ReceiptFile);
  if (BackupStatus = 'not_required') and not ExistingDataPresent then
    exit;
  if (BackupStatus <> 'backed_up') or
     (GetIniString('upgrade', 'verified', '', ReceiptFile) <> '1') or
     (BackupFile = '') or not FileExists(BackupFile) then
  begin
    Result := '升级回执未指向一个确切且已验证的备份文件。为避免无备份升级，安装已停止。';
    exit;
  end;
end;

function DeleteSelectedDesktopData: Boolean;
var
  Executable: String;
  ResultCode: Integer;
begin
  Result := False;
  ResultCode := 0;
  Executable := ExpandConstant('{app}\BidMonitorDesktop.exe');
  if not FileExists(Executable) then
  begin
    MsgBox('找不到真实桌面应用，无法安全验证并删除选定数据目录。卸载已停止，数据保留。',
           mbError, MB_OK);
    exit;
  end;
  if not Exec(Executable, '--delete-all-data "彻底删除桌面数据"',
              ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    MsgBox('无法运行桌面应用的数据保护入口。卸载已停止，未由安装器直接删除数据。',
           mbError, MB_OK);
    exit;
  end;
  if ResultCode <> 0 then
  begin
    MsgBox('选定桌面数据目录未能安全删除。卸载已停止；请查看应用诊断，不会删除其他目录。',
           mbError, MB_OK);
    exit;
  end;
  Result := True;
end;

function InitializeUninstall: Boolean;
var
  RequestedConfirmation: String;
  DataHome: String;
  DeleteConfirmed: Boolean;
begin
  Result := False;
  DeleteConfirmed := False;
  DataHome := SelectedDataHome;
  RequestedConfirmation := ExpandConstant('{param:DELETEDATA|}');

  if RequestedConfirmation <> '' then
  begin
    if RequestedConfirmation <> '彻底删除桌面数据' then
    begin
      { Custom MsgBox is not reliably suppressed by /VERYSILENT or /SUPPRESSMSGBOXES. }
      if not UninstallSilent then
        MsgBox('/DELETEDATA 确认短语不正确。卸载已停止，用户数据保持不变。', mbError, MB_OK);
      exit;
    end;
    DeleteConfirmed := True;
  end
  else if not UninstallSilent then
  begin
    { Default is retention. This first question is separate from Windows' uninstall command. }
    if MsgBox('程序将卸载，但用户数据默认保留。' #13#10#13#10 +
              '是否单独选择彻底删除这个桌面数据目录？' #13#10 + DataHome,
              mbConfirmation, MB_YESNO + MB_DEFBUTTON2) = IDYES then
      DeleteConfirmed :=
        MsgBox('最后确认：普通配置、数据库、日志和该目录内备份都会被删除。' #13#10#13#10 +
               '只处理：' + DataHome + #13#10 +
               '其他应用上下文和 Windows 凭据不在本操作中删除。',
               mbConfirmation, MB_YESNO + MB_DEFBUTTON2) = IDYES;
  end;

  if DeleteConfirmed and not DeleteSelectedDesktopData then
    exit;
  Result := True;
end;
