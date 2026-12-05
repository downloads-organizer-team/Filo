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

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[InstallDelete]
Type: files; Name: "{userprograms}\다운로드 정리\다운로드 정리.lnk"; Check: OwnsLegacyShortcut
Type: dirifempty; Name: "{userprograms}\다운로드 정리"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\runtime\organizer.exe"; WorkingDir: "{app}"; AppUserModelID: "DownloadsOrganizer.Filo"; IconFilename: "{app}\desktop\assets\downloads.ico"

[Run]
Filename: "{app}\runtime\organizer.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent


[Code]
function OwnsLegacyShortcut: Boolean;
var
  Link: String;
  Shell, Shortcut: Variant;
begin
  Result := False;
  Link := ExpandConstant('{userprograms}\다운로드 정리\다운로드 정리.lnk');
  if not FileExists(Link) then Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Shortcut := Shell.CreateShortcut(Link);
    Result := CompareText(Shortcut.TargetPath, ExpandConstant('{app}\runtime\organizer.exe')) = 0;
  except
    Log('Could not verify legacy shortcut ownership.');
  end;
end;
