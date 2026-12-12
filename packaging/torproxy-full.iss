#define AppName "TorProxy"
#ifndef AppVersion
  #define AppVersion "1.8.4"
#endif

[Setup]
; Share the product identity with the lightweight installer so this edition
; upgrades the same TorProxy installation instead of registering a second app.
AppId={{E3A4C7C1-5FAE-4B07-90F2-62CFA6A4D24D}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion} (Full)
AppPublisher=Nima Salamat
AppPublisherURL=https://github.com/nima-salamat/tor-proxy
AppSupportURL=https://github.com/nima-salamat/tor-proxy/issues
AppUpdatesURL=https://github.com/nima-salamat/tor-proxy/releases
DefaultDirName={code:GetDefaultInstallDir}
UsePreviousAppDir=yes
UsePreviousGroup=yes
DefaultGroupName=TorProxy
DisableProgramGroupPage=yes
AllowNoIcons=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
OutputDir=..\dist
OutputBaseFilename=TorProxy-Full-Setup-windows-x64
; Use the same current project ICO for the full installer executable.
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\_internal\assets\icon.ico
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=TorProxy (Full)
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
VersionInfoProductName=TorProxy Full
VersionInfoCompany=Nima Salamat
VersionInfoDescription=TorProxy full installer with Tor and sing-box bundles
VersionInfoCopyright=Copyright (C) 2026 Nima Salamat

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; This staged tree contains the frozen app plus the verified Tor Expert Bundle
; and the pinned sing-box archive under bundles/.
Source: "..\dist\TorProxy-Full\*"; DestDir: "{app}"; Excludes: "\bundles\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\TorProxy-Full\bundles\*"; DestDir: "{localappdata}\TorProxy\bundles"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall


[Dirs]
Name: "{localappdata}\TorProxy"; Flags: uninsneveruninstall
Name: "{localappdata}\TorProxy\bundles"; Flags: uninsneveruninstall
Name: "{userappdata}\TorProxy"; Flags: uninsneveruninstall

[Icons]
Name: "{autoprograms}\TorProxy"; Filename: "{app}\TorProxyLauncher.exe"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\assets\icon.ico"
Name: "{autodesktop}\TorProxy"; Filename: "{app}\TorProxyLauncher.exe"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\assets\icon.ico"; Tasks: desktopicon


[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\TorProxy.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\TorProxyLauncher.exe"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\TorProxy.exe"; ValueType: string; ValueName: "Path"; ValueData: "{app}"; Flags: uninsdeletekey

[Run]
Filename: "{app}\TorProxyLauncher.exe"; Description: "Launch TorProxy"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent

[Code]
const
  WM_TORPROXY_INSTALLER_SHUTDOWN = $84D2;

var
  DeleteUserDataOnUninstall: Boolean;
  LegacyBundlesToRemove: String;

function RequestTorProxyShutdown(): Boolean;
var
  WindowHandle: HWND;
  ShutdownMessage: Cardinal;
  Attempt: Integer;
begin
  Result := True;
  if (FindWindowByWindowName('TorProxy') = 0) and
     (FindWindowByClassName('TorProxy.LauncherWindow') = 0) then
    Exit;

  ShutdownMessage := RegisterWindowMessage('TorProxy.InstallerShutdown.v1');
  if ShutdownMessage = 0 then
  begin
    Result := False;
    Exit;
  end;

  Log('Requesting a safe TorProxy shutdown before replacing application files.');

  { The native splash window and Qt main window share the TorProxy caption.
    Retry against the current window so an installer launched during startup
    reaches the Qt window after the splash has handed off READY. }
  for Attempt := 1 to 120 do
  begin
    { Wait for the native launcher splash to hand off READY. It is not the
      application window and does not own the asynchronous service shutdown. }
    if FindWindowByClassName('TorProxy.LauncherWindow') = 0 then
    begin
      WindowHandle := FindWindowByWindowName('TorProxy');
      if WindowHandle = 0 then
      begin
        Result := True;
        Exit;
      end;
      PostMessage(WindowHandle, ShutdownMessage, 0, 0);
    end;
    Sleep(500);
  end;

  Result := False;
end;

function FindPreviousInstallDir(): String;
var
  Names: TArrayOfString;
  I: Integer;
  SubKey, DisplayName, Publisher, InstallLocation: String;
begin
  Result := '';
  if not RegGetSubkeyNames(
    HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall', Names
  ) then
    Exit;

  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    SubKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + Names[I];
    if RegQueryStringValue(HKCU, SubKey, 'DisplayName', DisplayName) and
       ((CompareText(DisplayName, 'TorProxy') = 0) or
        (CompareText(DisplayName, 'TorProxy (Full)') = 0)) and
       RegQueryStringValue(HKCU, SubKey, 'Publisher', Publisher) and
       (CompareText(Publisher, 'Nima Salamat') = 0) and
       RegQueryStringValue(HKCU, SubKey, 'InstallLocation', InstallLocation) and
       DirExists(InstallLocation) and
       (FileExists(AddBackslash(InstallLocation) + 'TorProxyLauncher.exe') or
        FileExists(AddBackslash(InstallLocation) + 'TorProxy.exe')) then
    begin
      Result := RemoveBackslash(InstallLocation);
      Exit;
    end;
  end;
end;

function GetDefaultInstallDir(Param: String): String;
var
  PreviousDir: String;
begin
  PreviousDir := FindPreviousInstallDir();
  if PreviousDir <> '' then
    Result := PreviousDir
  else
    Result := ExpandConstant('{localappdata}\Programs\TorProxy');
end;

function InitializeSetup(): Boolean;
begin
  { Qt 6.8 requires Windows 10 version 1809 (build 17763) or newer. }
  Result := GetWindowsVersion >= $0A004563;
  if not Result then
    MsgBox(
      'TorProxy requires Windows 10 version 1809 (build 17763) or newer.',
      mbError, MB_OK
    );
end;

function CopyDirectoryIfMissing(const SourceDir, DestinationDir: String): Boolean;
var
  FindRec: TFindRec;
  SourcePath, DestinationPath: String;
begin
  Result := False;
  if not DirExists(SourceDir) then
  begin
    Result := True;
    Exit;
  end;
  if not ForceDirectories(DestinationDir) then
    Exit;

  if FindFirst(AddBackslash(SourceDir) + '*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          { Never traverse junctions/symlinks while migrating old data. }
          if (FindRec.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) = 0 then
          begin
            SourcePath := AddBackslash(SourceDir) + FindRec.Name;
            DestinationPath := AddBackslash(DestinationDir) + FindRec.Name;
            if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            begin
              if not CopyDirectoryIfMissing(SourcePath, DestinationPath) then
                Exit;
            end
            else if not FileExists(DestinationPath) then
            begin
              if not CopyFile(SourcePath, DestinationPath, False) then
                Exit;
            end;
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PreviousDir, LegacyBundles, UserBundles: String;
begin
  Result := '';
  if not RequestTorProxyShutdown() then
  begin
    Result :=
      'TorProxy could not complete its safe shutdown. No application files were replaced. ' +
      'Resolve any active connection or system-tunnel operation, choose Exit from the TorProxy ' +
      'tray menu, and retry the installation. The installer never force-terminates TorProxy.';
    Exit;
  end;

  PreviousDir := FindPreviousInstallDir();
  if PreviousDir = '' then
    PreviousDir := ExpandConstant('{localappdata}\Programs\TorProxy');
  LegacyBundles := AddBackslash(PreviousDir) + 'bundles';
  UserBundles := ExpandConstant('{localappdata}\TorProxy\bundles');

  { Older Full installers stored Tor and sing-box beneath the application directory. Copy missing
    files before setup changes the application tree. Deletion is deliberately
    deferred until ssPostInstall, after CloseApplications has run. }
  if DirExists(LegacyBundles) and
     (CompareText(RemoveBackslash(LegacyBundles), RemoveBackslash(UserBundles)) <> 0) then
  begin
    if not CopyDirectoryIfMissing(LegacyBundles, UserBundles) then
    begin
      Result :=
        'TorProxy could not migrate the existing Tor/sing-box bundles to ' +
        UserBundles + '. Close applications using those files and try again. ' +
        'The old installation has been left unchanged.';
      Exit;
    end;
    LegacyBundlesToRemove := LegacyBundles;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (LegacyBundlesToRemove <> '') then
  begin
    { The app and its owned child processes had the opportunity to close before
      setup gets here. If an orphan still holds a bundle open, preserve that
      legacy copy; the migrated AppData copy is already complete and usable. }
    if DirExists(LegacyBundlesToRemove) and
       not DelTree(LegacyBundlesToRemove, True, True, True) then
      Log('Could not remove migrated legacy TorProxy bundles: ' + LegacyBundlesToRemove);
  end;
end;

function HasUninstallParameter(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
  begin
    if CompareText(ParamStr(I), Name) = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := RequestTorProxyShutdown();
  if not Result then
  begin
    MsgBox(
      'TorProxy could not complete its safe shutdown. Uninstallation has been cancelled ' +
      'without deleting application files or user data. Resolve any active connection ' +
      'or system-tunnel operation, choose Exit from the TorProxy tray menu, and retry.',
      mbError, MB_OK
    );
    Exit;
  end;

  DeleteUserDataOnUninstall := False;

  if HasUninstallParameter('/REMOVEUSERDATA') then
    DeleteUserDataOnUninstall := True
  else if HasUninstallParameter('/KEEPUSERDATA') or UninstallSilent then
    DeleteUserDataOnUninstall := False
  else
    DeleteUserDataOnUninstall :=
      MsgBox(
        'Do you also want to permanently delete TorProxy user data?' + #13#10 + #13#10 +
        'This includes settings, metadata, databases, Tor bundles, browser profiles, ' +
        'logs, cache, and the sing-box tunnel engine and state.' + #13#10 + #13#10 +
        'Choose No to keep your data for a future reinstall.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2
      ) = IDYES;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  LocalDataDir, RoamingDataDir: String;
begin
  if (CurUninstallStep = usPostUninstall) and DeleteUserDataOnUninstall then
  begin
    LocalDataDir := ExpandConstant('{localappdata}\TorProxy');
    RoamingDataDir := ExpandConstant('{userappdata}\TorProxy');

    if DirExists(LocalDataDir) and
       not DelTree(LocalDataDir, True, True, True) then
      Log('Could not completely remove TorProxy local data: ' + LocalDataDir);

    if DirExists(RoamingDataDir) and
       not DelTree(RoamingDataDir, True, True, True) then
      Log('Could not completely remove TorProxy roaming data: ' + RoamingDataDir);
  end;
end;
