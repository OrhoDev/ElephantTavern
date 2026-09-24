; ElephantTavern Windows installer (Inno Setup 6+)
; Build: after PyInstaller, run:
;   iscc desktop\windows\elephanttavern.iss
;
; Version override: iscc /DMyAppVersion=1.2.3 ...
; Signing:        iscc /DENABLE_SIGNING /Ssigntool=signtool.exe sign ... $f ...

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "ElephantTavern"
#define MyAppPublisher "Orho"
#define MyAppURL "https://github.com/OrhoDev/OrhoRPEngine"
#define MyAppExeName "ElephantTavern.exe"

; Repo root is two levels up from this .iss file
#define RepoRoot "..\.."
#define BuildDir RepoRoot + "\dist\ElephantTavern"

[Setup]
AppId={{E7A1B2C3-D4E5-4F60-9A1B-2C3D4E5F6071}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppComments=Local AI roleplay on your computer. Opens in your browser; a Setup sheet asks for a key or Ollama.
AppCopyright=Copyright (C) 2026 {#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoDescription=ElephantTavern Setup
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoCopyright=Copyright (C) 2026 {#MyAppPublisher}
VersionInfoOriginalFileName=ElephantTavern-Setup-x64.exe
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile={#RepoRoot}\LICENSE
InfoBeforeFile={#RepoRoot}\desktop\windows\info-before.txt
OutputDir={#RepoRoot}\dist\installer
OutputBaseFilename=ElephantTavern-Setup-x64
SetupIconFile={#RepoRoot}\frontend\public\favicon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
#if Defined ENABLE_SIGNING
SignTool=signtool
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
ReadyLabel1=Setup is ready to install ElephantTavern for this user account. It finishes quickly, then the app opens in your browser. A Setup sheet asks for a key or Ollama before you chat. Phone play on this Wi-Fi needs the Private firewall allow.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  FirewallRuleName = 'ElephantTavern Phone Access';

function FirewallProgramPath: String;
begin
  Result := ExpandConstant('{app}\{#MyAppExeName}');
end;

procedure RemoveFirewallRule;
var
  ResultCode: Integer;
  Args: String;
begin
  Args := 'advfirewall firewall delete rule name="' + FirewallRuleName + '"';
  if IsAdminInstallMode then
    Exec(ExpandConstant('{sys}\netsh.exe'), Args, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)
  else
    ShellExec('runas', ExpandConstant('{sys}\netsh.exe'), Args, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure AddFirewallRule;
var
  ResultCode: Integer;
  AddArgs, Combined: String;
begin
  AddArgs := 'advfirewall firewall add rule name="' + FirewallRuleName +
    '" dir=in action=allow enable=yes program="' + FirewallProgramPath +
    '" protocol=TCP localport=8000,8443 profile=private';
  if IsAdminInstallMode then
  begin
    Exec(ExpandConstant('{sys}\netsh.exe'),
      'advfirewall firewall delete rule name="' + FirewallRuleName + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\netsh.exe'), AddArgs, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end
  else
  begin
    Combined := '/c netsh advfirewall firewall delete rule name="' + FirewallRuleName +
      '" & netsh ' + AddArgs;
    ShellExec('runas', ExpandConstant('{sys}\cmd.exe'), Combined, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    AddFirewallRule;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveFirewallRule;
end;
