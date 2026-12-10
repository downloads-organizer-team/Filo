#define AppName "Filo"
#define Publisher "Downloads Organizer Team"
#define ProjectURL "https://github.com/downloads-organizer-team/Filo"

[Setup]
AppId={{BD44DEAC-A699-4C71-B471-9ABE30C90184}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
AppPublisherURL={#ProjectURL}
AppSupportURL={#ProjectURL}/issues
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName={#AppName}
DefaultDirName={localappdata}\Programs\Filo
DefaultGroupName={#AppName}
UsePreviousGroup=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
WizardImageFile=installer\wizard-image-100.png,installer\wizard-image-125.png,installer\wizard-image-150.png,installer\wizard-image-200.png,installer\wizard-image-250.png
WizardSmallImageFile=installer\wizard-small-100.png,installer\wizard-small-125.png,installer\wizard-small-150.png,installer\wizard-small-200.png,installer\wizard-small-250.png
SetupIconFile={#Stage}\desktop\assets\downloads.ico
UninstallDisplayIcon={app}\desktop\assets\downloads.ico
UninstallDisplayName={#AppName}
OutputBaseFilename=Filo-{#AppVersion}-Setup-x64
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Messages]
SetupWindowTitle=%1 설치
WizardSelectDir=설치 위치
SelectDirDesc={#AppName}를 어디에 설치할까요?
SelectDirLabel3=아래 폴더에 {#AppName}를 설치해요.
SelectDirBrowseLabel=그대로 진행하려면 [다음]을, 다른 폴더를 고르려면 [찾아보기]를 누르세요.
DiskSpaceGBLabel=최소 [gb] GB의 여유 공간이 필요해요.
DiskSpaceMBLabel=최소 [mb] MB의 여유 공간이 필요해요.
DirExistsTitle=폴더가 이미 있어요
DirExists=%1%n%n폴더가 이미 있어요. 이 폴더에 설치할까요?
DirDoesntExistTitle=폴더가 없어요
DirDoesntExist=%1%n%n폴더가 없어요. 새로 만들까요?
ReadyMemoDir=설치 위치:
WizardReady=설치 준비가 끝났어요
ReadyLabel1={#AppName}를 이 PC에 설치할게요.
ReadyLabel2a=[설치]를 누르면 바로 시작해요. 설정을 바꾸려면 [뒤로]를 누르세요.
ReadyLabel2b=[설치]를 누르면 바로 시작해요.
WizardPreparing=설치 준비 중
PreparingDesc={#AppName} 설치를 준비하고 있어요.
ApplicationsFound=아래 프로그램이 업데이트할 파일을 사용하고 있어요. 자동으로 닫고 계속하는 것을 권장해요.
ApplicationsFound2=아래 프로그램이 업데이트할 파일을 사용하고 있어요. 자동으로 닫고 계속하는 것을 권장해요. 설치가 끝나면 다시 실행해 드릴게요.
CloseApplications=자동으로 닫고 계속(&A)
DontCloseApplications=닫지 않고 계속(&D)
WizardInstalling=설치 중
InstallingLabel={#AppName}를 설치하고 있어요. 잠시만 기다려 주세요.
StatusClosingApplications=실행 중인 프로그램을 닫는 중...
StatusExtractFiles=파일을 복사하는 중...
StatusCreateIcons=시작 메뉴 바로 가기를 만드는 중...
StatusRollback=변경 내용을 되돌리는 중...
FinishedHeadingLabel=설치가 끝났어요
FinishedLabelNoIcons=이제 {#AppName}를 사용할 수 있어요.
FinishedLabel=이제 {#AppName}를 사용할 수 있어요. 시작 메뉴에서 언제든 다시 열 수 있어요.
ClickFinish=[마침]을 누르면 설치 창이 닫혀요.
FinishedRestartLabel=설치를 마치려면 PC를 다시 시작해야 해요. 지금 다시 시작할까요?
ExitSetupTitle=설치 취소
ExitSetupMessage=아직 설치가 끝나지 않았어요. 지금 닫으면 {#AppName}가 설치되지 않아요.%n%n나중에 설치 파일을 다시 실행하면 처음부터 설치할 수 있어요.%n%n설치를 취소할까요?

[CustomMessages]
LaunchProgram=지금 %1 실행하기
InstallingWebView2=Microsoft Edge WebView2 런타임을 설치하는 중...

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
#ifdef WebView2Bootstrapper
Source: "{#WebView2Bootstrapper}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2Runtime
#endif

[InstallDelete]
; Clean up the v1.0–v1.3 Electron runtime (~310 MiB) on in-place upgrades to v1.4+
Type: filesandordirs; Name: "{app}\runtime"
Type: files; Name: "{userprograms}\다운로드 정리\다운로드 정리.lnk"; Check: OwnsLegacyShortcut
Type: dirifempty; Name: "{userprograms}\다운로드 정리"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Filo.exe"; WorkingDir: "{app}"; AppUserModelID: "DownloadsOrganizer.Filo"; IconFilename: "{app}\desktop\assets\downloads.ico"

[Run]
#ifdef WebView2Bootstrapper
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "{cm:InstallingWebView2}"; Flags: runhidden waituntilterminated; Check: NeedsWebView2Runtime
#endif
Filename: "{app}\Filo.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent

[Code]
const
  WebView2Key32 = 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2Key64 = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasWebView2Version(RootKey: Integer; const SubKey: String): Boolean;
var
  Ver: String;
begin
  Result := RegQueryStringValue(RootKey, SubKey, 'pv', Ver) and (Ver <> '') and (Ver <> '0.0.0.0');
end;

function HasWebView2Runtime: Boolean;
begin
  Result :=
    HasWebView2Version(HKEY_LOCAL_MACHINE, WebView2Key32) or
    HasWebView2Version(HKEY_LOCAL_MACHINE, WebView2Key64) or
    HasWebView2Version(HKEY_CURRENT_USER, WebView2Key64);
end;

function NeedsWebView2Runtime: Boolean;
begin
  Result := not HasWebView2Runtime;
end;

function InitializeSetup: Boolean;
var
  ErrCode: Integer;
begin
  Result := True;
#ifndef WebView2Bootstrapper
  if NeedsWebView2Runtime then
  begin
    if MsgBox(
      '이 PC(Windows 10)에 Microsoft Edge WebView2 런타임이 설치되어 있지 않습니다.' + #13#10 +
      'Filo 1.4는 경량 실행을 위해 Windows 기본 WebView2 런타임을 사용합니다.' + #13#10#13#10 +
      '공식 Microsoft WebView2 다운로드 페이지를 열고 설치를 계속할까요?',
      mbConfirmation, MB_YESNO) = IDYES then
    begin
      ShellExec('open', 'https://go.microsoft.com/fwlink/p/?LinkId=2124703', '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
    end;
  end;
#endif
end;

function OwnsLegacyShortcut: Boolean;
var
  Link, Target: String;
  Shell, Shortcut: Variant;
begin
  Result := False;
  Link := ExpandConstant('{userprograms}\다운로드 정리\다운로드 정리.lnk');
  if not FileExists(Link) then Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Shortcut := Shell.CreateShortcut(Link);
    Target := Shortcut.TargetPath;
    Result :=
      (CompareText(Target, ExpandConstant('{app}\runtime\organizer.exe')) = 0) or
      (CompareText(Target, ExpandConstant('{app}\Filo.exe')) = 0);
  except
    Log('Could not verify legacy shortcut ownership.');
  end;
end;
