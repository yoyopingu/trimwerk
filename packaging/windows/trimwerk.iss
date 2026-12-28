; The installer. Called by build.py, which passes Version, Source, Output
; and Formats, a file with one extension per line.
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
AppName=Trimwerk
AppVersion={#Version}
AppVerName=Trimwerk {#Version}
AppPublisher=Trimwerk
DefaultDirName={localappdata}\Programs\Trimwerk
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
SetupIconFile={#Source}\trimwerk.ico
UninstallDisplayIcon={app}\trimwerk.ico
UninstallDisplayName=Trimwerk
OutputDir={#Output}
OutputBaseFilename=Trimwerk-Setup-{#Version}

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
de.PdfDocument=PDF-Dokument
en.PdfDocument=PDF document
de.OtherDocument=%1-Datei
en.OtherDocument=%1 file

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; An update replaces these whole, so that nothing of the old version is left.
; The plugins stay.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\programs"
Type: filesandordirs; Name: "{app}\app\tools"
; The program was called Folio. An update of that version stays in its folder.
Type: files; Name: "{app}\folio.ico"
Type: files; Name: "{autoprograms}\Folio.lnk"
Type: files; Name: "{autodesktop}\Folio.lnk"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; The name for the taskbar is also in tools/system.py.
Name: "{autoprograms}\Trimwerk"; Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\trimwerk.ico"; AppUserModelID: "Trimwerk.Trimwerk"
Name: "{autodesktop}\Trimwerk"; Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\trimwerk.ico"; AppUserModelID: "Trimwerk.Trimwerk"; Tasks: desktopicon

[Registry]
; The entries of the old name. Software\Folio\Folio holds the settings and stays:
; the program copies them at its first start.
Root: HKA; Subkey: "Software\Classes\Folio.pdf"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: none; ValueName: "Folio.pdf"; Flags: deletevalue
Root: HKA; Subkey: "Software\Folio\Capabilities"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: none; ValueName: "Folio"; Flags: deletevalue
; Offers Trimwerk under "Open with" and in the settings for default programs, for
; every format it opens. Which program opens a file stays the user's choice. Each
; format has a name of its own, or the Explorer would call them all the same.
Root: HKA; Subkey: "Software\Trimwerk\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Trimwerk"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Trimwerk\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Trimwerk"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Trimwerk"; ValueData: "Software\Trimwerk\Capabilities"; Flags: uninsdeletevalue
#define Ext
#define Kind
#define List
#sub Format
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}"; ValueType: string; ValueData: "{#Kind}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\Application"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Trimwerk"
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\Application"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{app}\trimwerk.ico"
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\Application"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "Trimwerk.Trimwerk"
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\DefaultIcon"; ValueType: string; ValueData: "{app}\trimwerk.ico"
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "Trimwerk"
; Without it the Explorer opens no more than 15 files at once. It still starts
; Trimwerk once per file; tools/shell/launches.py puts the selection together.
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\shell\open"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"
Root: HKA; Subkey: "Software\Classes\Trimwerk{#Ext}\shell\open\command"; ValueType: string; ValueData: """{#Run}"" {#Arguments} ""%1"""
Root: HKA; Subkey: "Software\Classes\{#Ext}\OpenWithProgids"; ValueType: string; ValueName: "Trimwerk{#Ext}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Trimwerk\Capabilities\FileAssociations"; ValueType: string; ValueName: "{#Ext}"; ValueData: "Trimwerk{#Ext}"
#endsub
#sub NextFormat
  #define public Ext Trim(FileRead(List))
  #if Ext != ""
    #define public Kind Ext == ".pdf" ? "{cm:PdfDocument}" : "{cm:OtherDocument," + UpperCase(Copy(Ext, 2)) + "}"
    #expr Format
  #endif
#endsub
#for {List = FileOpen(Formats); !FileEof(List); 0} NextFormat
#expr FileClose(List)

[Run]
Filename: "{#Run}"; Parameters: "{#Arguments}"; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,Trimwerk}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; What Python writes beside its files, LibreOffice's too. Plugins the user added are left alone.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\programs"
Type: filesandordirs; Name: "{app}\app\tools"
Type: dirifempty; Name: "{app}\app\plugins"
Type: dirifempty; Name: "{app}\app"
Type: dirifempty; Name: "{app}"
