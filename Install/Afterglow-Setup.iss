; Afterglow — Per-user Windows x64 Inno Setup 6 Installer
; Build on Windows with: ISCC.exe Install\Afterglow-Setup.iss
; Per-user install into %LOCALAPPDATA%\Programs\Afterglow (no admin required).
; Installs Personal Cinema + Afterglow Host (and SteamVR Private Overlay when staged in ..\build\overlay-stage).
; Preserves user config, OS keyring credentials and ~/Videos/Afterglow on upgrade/uninstall.

#define MyAppName "Afterglow"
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
SetupIconFile=..\C\ui\afterglow.ico
WizardImageFile=afterglow-wizard.bmp
WizardSmallImageFile=afterglow-wizard-small.bmp
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\C\ui\afterglow.ico
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "full"; Description: "Full installation (Host Console, Personal Cinema & SteamVR Overlay)"
Name: "compact"; Description: "Host Console & Personal Cinema only"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "core"; Description: "Personal Cinema & Afterglow Host (desktop player, browser capture & room cast)"; Types: full compact custom; Flags: fixed
#if DirExists("..\build\overlay-stage")
Name: "overlay"; Description: "SteamVR Private Overlay (in-headset floating cinema powered by CEF & OpenVR)"; Types: full custom
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; Stage the extracted Afterglow-Kit contents in ..\build\kit-stage\Afterglow before compiling.
Source: "..\build\kit-stage\Afterglow\*"; DestDir: "{app}"; Components: core; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "provision-windows.ps1"; DestDir: "{app}\Install"; Components: core; Flags: ignoreversion
#if DirExists("..\build\overlay-stage")
Source: "..\build\overlay-stage\*"; DestDir: "{app}\Overlay"; Components: overlay; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{autoprograms}\{#MyAppName}\Afterglow Host"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\C\ui\afterglow.ico"; Components: core
#if DirExists("..\build\overlay-stage")
Name: "{autoprograms}\{#MyAppName}\Afterglow SteamVR Overlay"; Filename: "{app}\Overlay\afterglow.exe"; WorkingDir: "{app}\Overlay"; IconFilename: "{app}\C\ui\afterglow.ico"; Components: overlay
#endif
Name: "{autoprograms}\{#MyAppName}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"; IconFilename: "{app}\C\ui\afterglow.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\C\ui\afterglow.ico"; Tasks: desktopicon; Components: core

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Install\provision-windows.ps1"" -InstallDir ""{app}"""; StatusMsg: "Provisioning Python runtime, dependencies, Chromium and FFmpeg check..."; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} Host"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
; Remove managed runtime/venv only; never delete user Videos\Afterglow or OS keyring credentials.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python-runtime"
