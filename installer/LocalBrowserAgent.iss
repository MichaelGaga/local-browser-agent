; Windows installer for Local Browser Agent (Inno Setup).
; Built on GitHub after each change: iscc /DAppVer=0.5.0 installer\LocalBrowserAgent.iss
; Installs for this Windows user only (no admin pop-up), adds a Start menu and desktop shortcut,
; and shows in Settings > Apps so it can be uninstalled. A new version installs over the old one.
; Settings, recordings and leads are kept in their own folders and are not removed on uninstall.

#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{B4AAAFF5-D5FE-4CDE-AE28-79CBC85D7FC4}
AppName=Local Browser Agent
AppVersion={#AppVer}
AppVerName=Local Browser Agent {#AppVer}
AppPublisher=Mike's Modding Workshop
VersionInfoVersion={#AppVer}
DefaultDirName={localappdata}\Programs\Local Browser Agent
DefaultGroupName=Local Browser Agent
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Local-Browser-Agent-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\Local Browser Agent.exe
UninstallDisplayName=Local Browser Agent
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Local Browser Agent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Clear out the old version's program files first, so nothing stale is left behind.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\Local Browser Agent"; Filename: "{app}\Local Browser Agent.exe"
Name: "{group}\Uninstall Local Browser Agent"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Local Browser Agent"; Filename: "{app}\Local Browser Agent.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Local Browser Agent.exe"; Description: "Open Local Browser Agent now"; Flags: nowait postinstall skipifsilent
