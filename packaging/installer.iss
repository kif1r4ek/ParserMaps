; Установщик ParserMaps (Inno Setup 6). Собирает dist\ParserMaps в один установщик.
; Запуск: iscc packaging\installer.iss  (после PyInstaller, см. build.bat)

#define AppName "ParserMaps"
#define AppVersion "0.0.2"
#define AppPublisher "ParserMaps"
#define AppExe "ParserMaps.exe"

[Setup]
AppId={{B3F1B0A2-5D4E-4C9A-9A2E-9F7C2D6E1A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=https://github.com/kif1r4ek/ParserMaps
AppSupportURL=https://github.com/kif1r4ek/ParserMaps/issues
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename={#AppName}-Setup
SetupIconFile=app.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#AppExe}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Всё содержимое onedir-сборки PyInstaller (включает data\geo.sqlite и ms-playwright)
Source: "..\dist\ParserMaps\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Данные пользователя (%LOCALAPPDATA%\ParserMaps) НЕ удаляются — только файлы установки.
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
