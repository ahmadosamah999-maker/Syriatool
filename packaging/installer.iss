; UNRUN: written for Inno Setup 6.3+ (CI pins 6.7.1); never compiled.
; Wraps the PyInstaller one-folder build (dist\SryaTool) into one Setup.exe.
; Build the folder first (packaging\build.bat). Paths are relative to this file.
; The installer sets no environment variables: device writes stay disabled.

#define AppName "SryaTool"
; The only place the version is defined. A release tag must be "v" + this value.
#define AppVersion "0.1.0"
; PLACEHOLDER: replace with the seller's legal name before selling.
#define AppPublisher "SryaTool Publisher"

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
OutputBaseFilename=SryaTool-Setup-{#AppVersion}
UninstallDisplayIcon={app}\SryaTool.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\SryaTool\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\SryaTool.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\SryaTool.exe"; Tasks: desktopicon

; No [UninstallDelete]: the technician's data under %USERPROFILE%\SryaTool is kept.
