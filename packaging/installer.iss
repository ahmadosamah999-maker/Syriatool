; Needs Inno Setup 6.5 or later, for Arabic.isl (CI pins 6.7.1). Compiled by CI; never installed yet.
; Wraps the PyInstaller one-folder build (dist\Syriatool) into one Setup.exe.
; Build the folder first (packaging\build.bat). Paths are relative to this file.
; The installer sets no environment variables: device writes stay disabled.

#define AppName "Syriatool"
; Keep in step with sryatool.__version__ and pyproject.toml (a test checks). A release tag must be "v" + this value.
#define AppVersion "0.1.0"
; PLACEHOLDER: replace with the seller's legal name before selling.
#define AppPublisher "Syriatool Publisher"

[Setup]
; Identifies the product across upgrades: never change it after the first release.
AppId={{80DBBDF5-300F-4FF4-B0CF-0F3E6180427B}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=Syriatool-Setup-{#AppVersion}
SetupIconFile=..\src\sryatool\assets\icon.ico
UninstallDisplayIcon={app}\Syriatool.exe
; Shown as a licence page during install.
LicenseFile=THIRD-PARTY-NOTICES.txt
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\Syriatool\*"; DestDir: "{app}"; Excludes: "\quick_tools.json"; Flags: ignoreversion recursesubdirs createallsubdirs
; The technician edits this one: an upgrade or uninstall keeps it. Each button in it is
; checked by the program, so letting users write it gives them no new command.
Source: "..\dist\Syriatool\quick_tools.json"; DestDir: "{app}"; Permissions: users-modify; Flags: onlyifdoesntexist uninsneveruninstall
Source: "THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "licenses\*.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion
; Google's own notices for adb; CI copies it here (optional for local builds).
Source: "..\vendor\adb\NOTICE.txt"; DestDir: "{app}\licenses"; DestName: "platform-tools-NOTICE.txt"; Flags: ignoreversion skipifsourcedoesntexist

[InstallDelete]
; On upgrade, drop the previous build's modules so none linger.
Type: filesandordirs; Name: "{app}\_internal"

[UninstallRun]
; A running adb server would keep its files locked.
Filename: "{app}\_internal\vendor\adb\adb.exe"; Parameters: "kill-server"; Flags: runhidden skipifdoesntexist; RunOnceId: "KillAdbServer"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Syriatool.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Syriatool.exe"; Tasks: desktopicon

[Code]
// The adb server outlives the program, and would keep the old adb.exe locked.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{app}\_internal\vendor\adb\adb.exe'), 'kill-server', '',
    SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

// No [UninstallDelete]: the technician's data under %USERPROFILE%\Syriatool is kept.
