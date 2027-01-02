; Inno Setup script for the Steward Windows installer.
; Built by windows/build.ps1 (see the "Windows installer" GitHub Actions workflow); don't run it by hand
; unless build.ps1 has already filled the build folder.
;
; What it installs:
;   C:\Program Files\Steward   the program: its own Python, Steward's code, the service wrapper
;   C:\ProgramData\Steward     your data (database, encryption key, backups), settings and logs.
;                              Only Windows itself (SYSTEM) and administrators can open it.
;                              Uninstalling leaves it in place.
; and a Windows service called Steward that starts with the computer, at http://127.0.0.1:8090.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\build\windows"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#define Port "8090"

[Setup]
AppId={{D8BCE860-7391-466E-B8FC-A28B18EAF74C}
AppName=Steward
AppVersion={#AppVersion}
AppVerName=Steward {#AppVersion}
AppPublisher=FlexTek LLC
AppPublisherURL=https://github.com/soundmanj2005/steward
AppSupportURL=https://github.com/soundmanj2005/steward/issues
DefaultDirName={autopf}\Steward
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile={#SourceDir}\LICENSE
SetupIconFile={#SourceDir}\steward.ico
UninstallDisplayIcon={app}\steward.ico
UninstallDisplayName=Steward
OutputDir={#OutputDir}
OutputBaseFilename=Steward-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Put a Steward shortcut on the desktop"; Flags: unchecked
Name: "lan"; Description: "Let my phone and other devices on my home network use Steward (needs a password)"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Your own settings file, only created the first time so an update never overwrites it
Source: "{#SourceDir}\steward.env.example"; DestDir: "{commonappdata}\Steward"; DestName: "steward.env"; Flags: onlyifdoesntexist uninsneveruninstall

[InstallDelete]
; An update replaces the program completely, so no files from the old version linger
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\static"

[INI]
Filename: "{app}\Steward.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://127.0.0.1:{#Port}/"

[Icons]
Name: "{autoprograms}\Steward"; Filename: "{app}\Steward.url"; IconFilename: "{app}\steward.ico"; Comment: "Open Steward in your browser"
Name: "{autoprograms}\Steward data folder"; Filename: "{commonappdata}\Steward"; Comment: "Database, settings, backups and logs (administrators only)"
Name: "{autodesktop}\Steward"; Filename: "{app}\Steward.url"; IconFilename: "{app}\steward.ico"; Tasks: desktopicon

[Run]
; Waits for Steward to answer, then opens it in the person's own (not elevated) browser
Filename: "powershell.exe"; Parameters: "-NoProfile -WindowStyle Hidden -Command ""for($i=0;$i -lt 60;$i++){{try{{Invoke-WebRequest http://127.0.0.1:{#Port}/healthz -UseBasicParsing -TimeoutSec 2|Out-Null;break}catch{{Start-Sleep 1}};Start-Process http://127.0.0.1:{#Port}/"""; Description: "Open Steward in my browser"; Flags: postinstall runasoriginaluser nowait runhidden skipifsilent

[UninstallRun]
Filename: "{app}\steward-service.exe"; Parameters: "stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopService"
Filename: "{app}\steward-service.exe"; Parameters: "uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Steward"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveFirewall"

[UninstallDelete]
Type: files; Name: "{app}\Steward.url"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\static"

[Code]
var
  PasswordPage: TInputQueryWizardPage;

function HomeDir(): String;
begin
  Result := ExpandConstant('{commonappdata}\Steward');
end;

function InstallerEnv(): String;
begin
  Result := HomeDir() + '\installer.env';
end;

{ The network password saved by an earlier install, so an update doesn't have to ask again }
function SavedPassword(): String;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Result := '';
  if LoadStringsFromFile(InstallerEnv(), Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Pos('STEWARD_PASSWORD=', Lines[I]) = 1 then
        Result := Copy(Lines[I], Length('STEWARD_PASSWORD=') + 1, MaxInt);
end;

function ChosenPassword(): String;
begin
  Result := ExpandConstant('{param:StewardPassword|}');
  if Result = '' then
    Result := PasswordPage.Values[0];
  if Result = '' then
    Result := SavedPassword();
end;

procedure RunHidden(const FileName, Params: String);
var
  Code: Integer;
begin
  if Exec(FileName, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Log(FileName + ' ' + Params + ' -> ' + IntToStr(Code))
  else
    Log(FileName + ' ' + Params + ' could not start: ' + SysErrorMessage(Code));
end;

procedure InitializeWizard();
begin
  PasswordPage := CreateInputQueryPage(wpSelectTasks,
    'Network password',
    'Other devices on your network will need this password to open Steward.',
    'Use at least 12 characters. Later you can add a sign-in for each person under Settings > People, ' +
    'and then this password is no longer used.' + #13#10#13#10 +
    'Updating and already set one? Leave both boxes empty to keep it.');
  PasswordPage.Add('Password:', True);
  PasswordPage.Add('Type it again:', True);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = PasswordPage.ID) and not WizardIsTaskSelected('lan');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  { A silent install can't answer a message box; it gives the password as /StewardPassword=
    and WriteInstallerEnv checks it instead }
  if (CurPageID = PasswordPage.ID) and not WizardSilent() then
  begin
    if (PasswordPage.Values[0] = '') and (PasswordPage.Values[1] = '') and (SavedPassword() <> '') then
      Exit;
    if Length(PasswordPage.Values[0]) < 12 then
    begin
      MsgBox('The password needs at least 12 characters.', mbError, MB_OK);
      Result := False;
    end
    else if PasswordPage.Values[0] <> PasswordPage.Values[1] then
    begin
      MsgBox('The two passwords are different. Type the same one in both boxes.', mbError, MB_OK);
      Result := False;
    end
    else if (Trim(PasswordPage.Values[0]) <> PasswordPage.Values[0]) or (Pos('"', PasswordPage.Values[0]) > 0) or (Pos('''', PasswordPage.Values[0]) > 0) then
    begin
      MsgBox('The password can''t start or end with a space or contain quote marks.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

{ Stop the running service so its files can be replaced }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\steward-service.exe')) then
    RunHidden(ExpandConstant('{app}\steward-service.exe'), 'stop');
end;

procedure WriteInstallerEnv();
var
  Lines: TArrayOfString;
  Password: String;
begin
  if WizardIsTaskSelected('lan') then
  begin
    Password := ChosenPassword();
    if (Length(Password) < 12) and WizardSilent() then
      RaiseException('Network access needs a password of 12+ characters: add /StewardPassword=... to the command line.');
    SetArrayLength(Lines, 4);
    Lines[0] := '# Written by the Steward installer each time it runs. Run the installer again to change these.';
    Lines[1] := 'STEWARD_HOST=0.0.0.0';
    Lines[2] := 'STEWARD_PORT={#Port}';
    Lines[3] := 'STEWARD_PASSWORD=' + Password;
  end
  else
  begin
    SetArrayLength(Lines, 3);
    Lines[0] := '# Written by the Steward installer each time it runs. Run the installer again to change these.';
    Lines[1] := 'STEWARD_HOST=127.0.0.1';
    Lines[2] := 'STEWARD_PORT={#Port}';
  end;
  if not SaveStringsToUTF8File(InstallerEnv(), Lines, False) then
    RaiseException('Could not write ' + InstallerEnv());
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Svc: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  ForceDirectories(HomeDir() + '\data');
  ForceDirectories(HomeDir() + '\logs');
  WriteInstallerEnv();
  { The data folder holds the database, its encryption key and the network password. Steward's own
    "owner only" file setting does nothing on Windows, so lock the whole folder to SYSTEM (S-1-5-18,
    which the service runs as) and Administrators (S-1-5-32-544). }
  RunHidden(ExpandConstant('{sys}\icacls.exe'),
    '"' + HomeDir() + '" /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F /Q');
  { Then make everything inside inherit exactly that (the (OI)(CI) flags above only apply to folders) }
  RunHidden(ExpandConstant('{sys}\icacls.exe'), '"' + HomeDir() + '\*" /reset /T /C /Q');

  RunHidden(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall delete rule name="Steward"');
  if WizardIsTaskSelected('lan') then
    RunHidden(ExpandConstant('{sys}\netsh.exe'),
      'advfirewall firewall add rule name="Steward" dir=in action=allow protocol=TCP localport={#Port} profile=private,domain');

  Svc := ExpandConstant('{app}\steward-service.exe');
  RunHidden(Svc, 'stop');
  RunHidden(Svc, 'install');   { does nothing if it's already installed }
  RunHidden(Svc, 'start');
end;
