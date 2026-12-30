; Builds Eshu-Setup.exe from dist\Eshu. Run installer.ps1, which passes the version in.
#ifndef AppVersion
  #error Run installer.ps1 so the version is set.
#endif

[Setup]
; Never change AppId: it is how a newer setup finds the copy already installed.
AppId={{7C1E4B52-9A3D-4F6E-B8D2-5E0A6C91D4F7}
AppName=Eshu
AppVersion={#AppVersion}
AppVerName=Eshu {#AppVersion}
AppPublisher=Major Smitty
AppPublisherURL=https://github.com/MajorSmitty/Eshu
AppSupportURL=https://discord.com/invite/FGsf2wtXQ4
; Installed for the current user only: no admin prompt, and Eshu can update itself.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Eshu
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; The name desktop.py gives its single-copy lock, so setup asks to close a running Eshu.
AppMutex=EshuDesktop
SetupMutex=EshuSetup
SetupIconFile=eshu.ico
UninstallDisplayIcon={app}\Eshu.exe
UninstallDisplayName=Eshu
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
OutputDir=.
OutputBaseFilename=Eshu-Setup

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"

[InstallDelete]
; Left over from an older version
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Eshu\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "HELP.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD-PARTY.txt"; DestDir: "{app}"; Flags: ignoreversion
; The license text travels with the program
Source: "LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\Eshu"; Filename: "{app}\Eshu.exe"
Name: "{autodesktop}\Eshu"; Filename: "{app}\Eshu.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Eshu.exe"; Description: "Start Eshu"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Updates installed from inside Eshu add files the uninstaller doesn't know about.
Type: filesandordirs; Name: "{app}\_internal"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  WebViewKey = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

var
  NeedsPage: TWizardPage;

function HasOllama: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe'))
    or FileExists(ExpandConstant('{commonpf}\Ollama\ollama.exe'))
    or (FileSearch('ollama.exe', GetEnv('PATH')) <> '');
end;

function HasWebView: Boolean;
var
  Version: String;
begin
  Result := (RegQueryStringValue(HKLM32, 'SOFTWARE\' + WebViewKey, 'pv', Version)
    or RegQueryStringValue(HKCU, 'Software\' + WebViewKey, 'pv', Version))
    and (Version <> '') and (Version <> '0.0.0.0');
end;

procedure OpenPage(const Url: String);
var
  Code: Integer;
begin
  ShellExec('open', Url, '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

procedure GetOllama(Sender: TObject);
begin
  OpenPage('https://ollama.com/download');
end;

procedure GetWebView(Sender: TObject);
begin
  OpenPage('https://developer.microsoft.com/microsoft-edge/webview2/');
end;

procedure AddNeed(var Top: Integer; const Words, Button: String; OnClick: TNotifyEvent);
var
  Info: TNewStaticText;
  Get: TNewButton;
begin
  Info := TNewStaticText.Create(NeedsPage);
  Info.Parent := NeedsPage.Surface;
  Info.Top := Top;
  Info.Width := NeedsPage.SurfaceWidth;
  Info.AutoSize := False;
  Info.Height := ScaleY(64);
  Info.WordWrap := True;
  Info.Caption := Words;
  Get := TNewButton.Create(NeedsPage);
  Get.Parent := NeedsPage.Surface;
  Get.Top := Top + ScaleY(68);
  Get.Width := ScaleX(180);
  Get.Height := ScaleY(25);
  Get.Caption := Button;
  Get.OnClick := OnClick;
  Top := Top + ScaleY(112);
end;

procedure InitializeWizard;
var
  Top: Integer;
begin
  if HasOllama and HasWebView then
    exit;
  NeedsPage := CreateCustomPage(wpWelcome, 'Before you continue',
    'Eshu needs the following on this computer. You can install it now or after setup.');
  Top := 0;
  if not HasOllama then
    AddNeed(Top, 'Ollama runs the AI models. It was not found. Download it, install it, then come back and click Next. If this computer will only connect to Eshu on another one, you can skip it.',
      'Download Ollama', @GetOllama);
  if not HasWebView then
    AddNeed(Top, 'Microsoft Edge WebView2 draws the Eshu window. It was not found.',
      'Download WebView2', @GetWebView);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Command: String;
begin
  // "Start with Windows" switched on in an older copy should start this one.
  if (CurStep = ssPostInstall) and RegQueryStringValue(HKCU, RunKey, 'Eshu', Command) then
    RegWriteStringValue(HKCU, RunKey, 'Eshu', '"' + ExpandConstant('{app}\Eshu.exe') + '" --startup');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Command, Data: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  if RegQueryStringValue(HKCU, RunKey, 'Eshu', Command)
    and (Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Command)) > 0) then
    RegDeleteValue(HKCU, RunKey, 'Eshu');
  Data := ExpandConstant('{userappdata}\Eshu');
  // Keeping the data is the default, including for a silent uninstall.
  if DirExists(Data) and (SuppressibleMsgBox('Also delete your Eshu accounts, chats, notes and files?' + #13#10#13#10
      + 'Choose No to keep them for next time.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES) then
    DelTree(Data, True, True, True);
end;
