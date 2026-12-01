; Inno Setup script of the FX Lab installer (M10). Built by tools/build-release.ps1 after
; PyInstaller has written app/dist/FxLab:
;   ISCC.exe /DAppVersion=0.1.0 /DAppCommit=abcdef123456 packaging\fxlab.iss
; Installs per user by default (no administrator rights needed). Uninstalling removes the
; program only: the data folder %LOCALAPPDATA%\FxLab (database, bars, settings, logs) stays.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppCommit
  #define AppCommit "unknown"
#endif

[Setup]
AppId={{002E6E06-78A3-4425-A186-6BCDD75692E8}
AppName=FX Lab
AppVersion={#AppVersion}
AppVerName=FX Lab {#AppVersion} ({#AppCommit})
AppPublisher=FX Lab
DefaultDirName={autopf}\FX Lab
DefaultGroupName=FX Lab
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\release
OutputBaseFilename=FxLab-{#AppVersion}-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\fxlab-ui.exe
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\FxLab\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\config\fxlab.example.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\docs\05_Operations_Guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\FX Lab"; Filename: "{app}\fxlab-ui.exe"
Name: "{group}\FX Lab command line"; Filename: "{cmd}"; Parameters: "/k cd /d ""{app}"" && fxlab.exe --help"; WorkingDir: "{app}"
Name: "{group}\Operations guide"; Filename: "{app}\docs\05_Operations_Guide.md"
Name: "{group}\{cm:UninstallProgram,FX Lab}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\FX Lab"; Filename: "{app}\fxlab-ui.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\fxlab-ui.exe"; Description: "{cm:LaunchProgram,FX Lab}"; Flags: nowait postinstall skipifsilent
