; Установщик Minimap Writer (Inno Setup). Собирается на GitHub в release.yml.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{8C1F5B6E-4C1A-4E8B-9F7A-5D2B6A1C3E90}
AppName=Minimap Writer
AppVersion={#MyAppVersion}
AppVerName=Minimap Writer {#MyAppVersion}
AppPublisher=accmusic
AppPublisherURL=https://github.com/accmusic/minimap-writer
VersionInfoVersion={#MyAppVersion}
VersionInfoDescription=Minimap Writer Setup
VersionInfoProductName=Minimap Writer
; Ставим в папку пользователя: не нужны права администратора,
; и программа сама может обновлять свой exe и хранить config.json рядом.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\MinimapWriter
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=MinimapWriter-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\MinimapWriter.exe
UninstallDisplayName=Minimap Writer
CloseApplications=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\MinimapWriter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Minimap Writer"; Filename: "{app}\MinimapWriter.exe"
Name: "{autodesktop}\Minimap Writer"; Filename: "{app}\MinimapWriter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MinimapWriter.exe"; Description: "{cm:LaunchProgram,Minimap Writer}"; Flags: nowait postinstall skipifsilent

[InstallDelete]
; остатки старых версий (1.0.x были одним exe и обновлялись подменой файла)
Type: files; Name: "{app}\MinimapWriter.exe.new"

[UninstallDelete]
Type: files; Name: "{app}\MinimapWriter.exe.new"
Type: filesandordirs; Name: "{app}\_internal"
