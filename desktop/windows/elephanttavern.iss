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
#define MyAppPublisher "OrhoDev"
#define MyAppURL "https://github.com/OrhoDev/OrhoRPEngine"
#define MyAppExeName "ElephantTavern.exe"

; Repo root is two levels up from this .iss file
#define RepoRoot "..\.."
#define BuildDir RepoRoot + "\dist\ElephantTavern"

[Setup]
AppId={{E7A1B2C3-D4E5-4F60-9A1B-2C3D4E5F6071}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile={#RepoRoot}\LICENSE
OutputDir={#RepoRoot}\dist\installer
OutputBaseFilename=ElephantTavern-Setup-x64
SetupIconFile={#RepoRoot}\frontend\public\favicon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
#if Defined ENABLE_SIGNING
SignTool=signtool
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
