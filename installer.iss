; recoil6 installer.  Produces recoil6-setup.exe in dist/installer/.
; Run via:  "C:\Program Files\Inno Setup 7\ISCC.exe" installer.iss

#define AppName "recoil6"
#define AppVersion "1.0"
#define AppPublisher "Kq1an"
#define AppURL "https://github.com/Kq1an/recoil6"
#define AppExeName "recoil6.exe"

[Setup]
AppId={{B8A1F3C2-5E9D-4B4A-9C2E-7F0D8A1E6B4F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\recoil6
DefaultGroupName=recoil6
DisableProgramGroupPage=yes
OutputBaseFilename=recoil6-setup
OutputDir=dist\installer
SetupIconFile=counter\assets\app.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "dist\recoil6.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\pico-firmware.zip"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\recoil6"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Pico firmware (zip)"; Filename: "{app}\pico-firmware.zip"
Name: "{group}\Uninstall recoil6"; Filename: "{uninstallexe}"
Name: "{autodesktop}\recoil6"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch recoil6"; Flags: nowait postinstall skipifsilent
