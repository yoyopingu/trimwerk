; The installer. Called by build.py, which passes Version, Source and Output.
;
; Per user, without administrator rights: a copy shop's computer often has
; none to give, and the plugins folder has to stay writable.

#define Run "{app}\python\pythonw.exe"
; -E -s: do not let another Python on the same computer have a say.
; Four quotes: the preprocessor makes two of them, and those mean one below.
#define Arguments "-E -s """"{app}\app\main.py"""""

[Setup]
; Never change the AppId: it is how an update finds the version before it.
AppId={{7B0C4C39-5A57-4B0B-9C5D-2F0B8A1E6D41}
AppName=Folio
AppVersion={#Version}
AppVerName=Folio {#Version}
AppPublisher=Folio
DefaultDirName={localappdata}\Programs\Folio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; What Qt 6 needs: Windows 10 1809.
MinVersion=10.0.17763
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
SetupIconFile={#Source}\folio.ico
UninstallDisplayIcon={app}\folio.ico
UninstallDisplayName=Folio
OutputDir={#Output}
OutputBaseFilename=Folio-Setup-{#Version}

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
de.PdfDocument=PDF-Dokument
en.PdfDocument=PDF document

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; An update replaces these whole, so that nothing of the old version is left.
; The plugins stay.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\programs"
Type: filesandordirs; Name: "{app}\app\tools"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; The name for the taskbar is also in tools/system.py.
Name: "{autoprograms}\Folio"; Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\folio.ico"; AppUserModelID: "Folio.Folio"
Name: "{autodesktop}\Folio"; Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\folio.ico"; AppUserModelID: "Folio.Folio"; Tasks: desktopicon

[Registry]
; Offers Folio under "Open with" and in the settings for default programs.
; Which program opens a PDF stays the user's choice.
Root: HKA; Subkey: "Software\Classes\Folio.pdf"; ValueType: string; ValueData: "{cm:PdfDocument}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Folio.pdf\Application"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Folio"
Root: HKA; Subkey: "Software\Classes\Folio.pdf\Application"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{app}\folio.ico"
Root: HKA; Subkey: "Software\Classes\Folio.pdf\Application"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "Folio.Folio"
Root: HKA; Subkey: "Software\Classes\Folio.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\folio.ico"
Root: HKA; Subkey: "Software\Classes\Folio.pdf\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "Folio"
Root: HKA; Subkey: "Software\Classes\Folio.pdf\shell\open\command"; ValueType: string; ValueData: """{#Run}"" {#Arguments} ""%1"""
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "Folio.pdf"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Folio\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Folio"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Folio\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Folio"
Root: HKA; Subkey: "Software\Folio\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "Folio.pdf"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Folio"; ValueData: "Software\Folio\Capabilities"; Flags: uninsdeletevalue

[Run]
Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,Folio}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; What Python writes beside its files, LibreOffice's too. Plugins the user added are left alone.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\programs"
Type: filesandordirs; Name: "{app}\app\tools"
Type: dirifempty; Name: "{app}\app\plugins"
Type: dirifempty; Name: "{app}\app"
Type: dirifempty; Name: "{app}"
