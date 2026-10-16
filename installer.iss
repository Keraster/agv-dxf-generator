#ifndef AppVersion
  #define AppVersion "2.10.1"
#endif
#ifndef ReleaseDir
  #define ReleaseDir "dist\product"
#endif
#ifndef InstallerDir
  #define InstallerDir "dist"
#endif

[Setup]
AppId={{8E8FD4A6-A532-48C1-9EDE-E64B9D239CC5}
AppName=AGV Метки
AppVersion={#AppVersion}
AppPublisher=Keraster
AppPublisherURL=https://github.com/Keraster/agv-dxf-generator
DefaultDirName={localappdata}\Programs\AGV-Metki
DefaultGroupName=AGV Метки
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#InstallerDir}
OutputBaseFilename=AGV-Metki-Setup-{#AppVersion}
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\AGV_DXF_Generator.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=AGV Метки
VersionInfoVersion={#AppVersion}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
Source: "{#ReleaseDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "source\*"

[Icons]
Name: "{group}\AGV Метки"; Filename: "{app}\AGV_DXF_Generator.exe"
Name: "{group}\Инструкция"; Filename: "{app}\Руководство.html"
Name: "{group}\Удалить AGV Метки"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AGV Метки"; Filename: "{app}\AGV_DXF_Generator.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AGV_DXF_Generator.exe"; Description: "Запустить AGV Метки"; Flags: nowait postinstall skipifsilent

; User settings and export folders are intentionally never listed in UninstallDelete.
