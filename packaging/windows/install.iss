; install.exe at the top of the repository: fetches the newest setup from the
; GitHub releases and runs it. Called by `build.py install.exe`, which passes
; Icon and Output.
;
; The setup itself is about 300 MB, and GitHub takes no file above 100 MB into a
; repository. This one names no version, so it only has to be built again when
; something in here changes, not for every release.

#define Setup "https://github.com/yoyopingu/trimwerk/releases/latest/download/Trimwerk-Setup.exe"
; Where trimwerk.iss (its AppId) notes the folder it installed to.
#define Installed "Software\Microsoft\Windows\CurrentVersion\Uninstall\{7B0C4C39-5A57-4B0B-9C5D-2F0B8A1E6D41}_is1"

[Setup]
AppName=Trimwerk
AppVerName=Trimwerk
AppVersion=1
AppPublisher=Trimwerk
; It leaves nothing behind. The setup it runs brings the uninstaller.
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
MinVersion=10.0.17763
ShowLanguageDialog=auto
WizardStyle=modern
SetupIconFile={#Icon}
OutputDir={#Output}
OutputBaseFilename=install

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
de.ReadyLabel1=Trimwerk wird heruntergeladen (etwa 300 MB) und installiert.
en.ReadyLabel1=Trimwerk will be downloaded (about 300 MB) and installed.
de.ReadyLabel2b=Klicken Sie auf "Installieren". Mehr ist nicht zu tun.
en.ReadyLabel2b=Click "Install". There is nothing else to do.

[CustomMessages]
de.Failed=Trimwerk wurde nicht installiert (Code %1).
en.Failed=Trimwerk was not installed (code %1).

[Run]
Filename: "{code:Folder}python\pythonw.exe"; Parameters: "-E -s ""{code:Folder}app\main.py"""; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,Trimwerk}"; Flags: nowait postinstall skipifsilent

[Code]
var
  Download: TDownloadWizardPage;

procedure InitializeWizard;
begin
  Download := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
end;

function Folder(Unused: String): String;
begin
  if not RegQueryStringValue(HKCU, '{#Installed}', 'InstallLocation', Result) then
    Result := '';
end;

{ Here and not in a later step: a text returned from here stops the wizard and
  is shown, so a failure cannot end on the page that reports success. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  Download.Clear;
  Download.Add('{#Setup}', 'Trimwerk-Setup.exe', '');
  Download.Show;
  try
    try
      Download.Download;
    except
      Result := GetExceptionMessage;
    end;
  finally
    Download.Hide;
  end;
  if Result <> '' then
    exit;
  { /SILENT asks nothing, but shows the progress and any error. }
  if not Exec(ExpandConstant('{tmp}\Trimwerk-Setup.exe'),
              '/SILENT /NORESTART /LANG=' + ActiveLanguage, '', SW_SHOW,
              ewWaitUntilTerminated, Code) then
    Result := SysErrorMessage(Code)
  else if Code <> 0 then
    Result := FmtMessage(CustomMessage('Failed'), [IntToStr(Code)]);
end;
