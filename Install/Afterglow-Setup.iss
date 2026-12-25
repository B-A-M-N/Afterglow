; Afterglow Host — Per-user Windows x64 Inno Setup 6 Installer
; Build on Windows with: ISCC.exe Install\Afterglow-Setup.iss
; Per-user install into %LOCALAPPDATA%\Programs\Afterglow (no admin required).
; Preserves user config, OS keyring credentials and ~/Videos/Afterglow on upgrade/uninstall.

#define MyAppName "Afterglow Host"
#define MyAppVersion "0.6.0"
#define MyAppPublisher "Afterglow"
#define MyAppExeName "Start-Afterglow-Windows.cmd"

[Setup]
AppId={{8D6B4F3E-4C1D-4B8F-9A2E-1F7E3D9A6B5C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\Afterglow
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
OutputDir=..\dist\windows-installer
OutputBaseFilename=Afterglow-Setup-x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#MyAppName}
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; Stage the extracted Afterglow-Kit contents in ..\build\kit-stage\Afterglow before compiling.
Source: "..\build\kit-stage\Afterglow\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "provision-windows.ps1"; DestDir: "{app}\Install"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Install\provision-windows.ps1"" -InstallDir ""{app}"""; StatusMsg: "Provisioning Python runtime, dependencies, Chromium and FFmpeg check..."; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
; Remove managed runtime/venv only; never delete user Videos\Afterglow or OS keyring credentials.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python-runtime"
