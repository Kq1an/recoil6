; R6 Counter installer.  Produces R6CounterSetup.exe in dist/installer/.
; Run via:  "C:\Program Files\Inno Setup 7\ISCC.exe" installer.iss

#define AppName "R6 Counter"
#define AppVersion "1.0"
#define AppPublisher "Kq1an"
#define AppURL "https://github.com/Kq1an/recoil6"
#define AppExeName "R6 Counter.exe"

[Setup]
AppId={{B8A1F3C2-5E9D-4B4A-9C2E-7F0D8A1E6B4F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\R6Counter
DefaultGroupName=R6 Counter
DisableProgramGroupPage=yes
LicenseFile=
InfoBeforeFile=
OutputBaseFilename=R6CounterSetup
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
Source: "dist\R6 Counter.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\pico-firmware.zip"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\R6 Counter"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Pico firmware (zip)"; Filename: "{app}\pico-firmware.zip"
Name: "{group}\Uninstall R6 Counter"; Filename: "{uninstallexe}"
Name: "{autodesktop}\R6 Counter"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch R6 Counter"; Flags: nowait postinstall skipifsilent
