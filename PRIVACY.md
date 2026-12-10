# 개인정보처리방침 / Privacy Policy

**시행일 / Effective Date:** 2026-12-06  
**앱 이름 / Application:** Filo  
**개발자 / Developer:** Downloads Organizer Team

---

## 한국어

Filo는 사용자의 PC에서만 동작하는 로컬 파일 검색·정리 데스크톱 앱입니다. Downloads Organizer Team(이하 "개발자")은 사용자의 개인정보를 수집하거나 외부로 전송하지 않습니다.

### 1. 수집하는 개인정보
Filo는 **어떠한 개인정보도 수집하지 않습니다.**
- 회원가입, 로그인, 계정 정보를 요구하지 않습니다.
- 파일 이름, 파일 내용, 폴더 구조, 검색어, 사용 통계, 오류 보고서(텔레메트리)를 개발자 서버나 제3자에게 전송하지 않습니다.
- 광고 SDK, 분석 도구(Analytics), 추적기를 포함하지 않습니다.

### 2. 기기(로컬) 내 파일 접근 및 저장 데이터
Filo는 모든 파일 검색·정리 기능을 **사용자 PC 내부에서만** 처리하며 외부 네트워크 요청을 발생시키지 않습니다. 기능별 로컬 접근 범위는 다음과 같습니다.
- **파일 검색:** 현재 Windows 계정이 읽을 수 있는 로컬 고정 드라이브의 파일·폴더 이름과 기본 파일 메타데이터를 기기 내에서만 색인합니다(관리자 권한 상승 없음, 검색어·실행 이력 미저장).
- **파일 정리:** 사용자가 선택한 폴더를 대상으로만 파일명, 확장자, 문서 미리보기 텍스트(PDF·Office·텍스트 등), 로컬 다운로드 출처 메타데이터(`Zone.Identifier`)를 기기 내 메모리에서 분석해 분류·중복 검사·정리 및 되돌리기를 수행합니다.
- **이미지 속 글자 읽기(OCR, 선택 · 기본 꺼짐):** 사용자가 켠 경우에만 Windows에 내장된 글자 인식(Windows.Media.Ocr)으로 스크린샷·캡처 이미지의 글자를 PC 안에서 읽습니다. 읽은 글자는 다음 분석을 빠르게 하려고 `%LOCALAPPDATA%\MoaFileReview`의 캐시 파일에만 저장합니다.
- **로컬 저장 위치:** 앱 설정, 파일 이동·되돌리기 이력, 앱 전용 로컬 검색 색인(Everything 인스턴스) 및 WebView2 프로필 데이터는 사용자 PC의 `%LOCALAPPDATA%\MoaFileReview` 및 `%LOCALAPPDATA%\com.downloadsorganizer.filo` 폴더에만 저장됩니다.
- **삭제 방법:** 사용자는 언제든지 위 로컬 폴더를 직접 삭제하거나 앱을 제거하여 저장된 로컬 데이터를 지울 수 있습니다.

### 3. 제3자 제공 및 외부 통신
Filo는 수집하는 개인정보가 없으므로 제3자에게 개인정보를 제공, 공유 또는 판매하지 않습니다. 앱 실행 중 외부 서버와 통신하지 않습니다. 단 하나의 예외는 사용자가 `추가 옵션`에서 **AI 팩 받기**를 직접 누를 때입니다. 이때 PyPI(files.pythonhosted.org)와 npm(registry.npmjs.org)에서 공개된 라이브러리와 AI 모델 파일만 내려받으며, 파일 이름·내용·검색어 등 사용자 데이터는 보내지 않습니다. 받은 모델은 PC 안에서만 실행됩니다.

### 4. 아동의 개인정보
Filo는 연령을 불문하고 어떠한 사용자의 개인정보도 수집하지 않습니다.

### 5. 개인정보처리방침의 변경
본 방침이 변경되는 경우 저장소의 본 문서(`PRIVACY.md`)를 통해 변경 내용과 시행일을 공지합니다.

### 6. 문의처
개인정보처리방침과 관련된 문의는 아래 공식 저장소 이슈 트래커로 연락해 주세요.
- GitHub Issues: https://github.com/downloads-organizer-team/Filo/issues

---

## English

Filo is a local-only desktop application for searching and organizing files on Windows. Downloads Organizer Team ("we", "us", or "our") does not collect, store on external servers, or share any personal information.

### 1. Information We Collect
Filo **does not collect any personal data.**
- No account registration, sign-in, or personal profile is required.
- File names, file contents, directory structures, search queries, usage analytics, and crash/telemetry reports are never transmitted to our servers or any third party.
- Filo does not include advertising SDKs, analytics trackers, or third-party data collection libraries.

### 2. Local File Access and On-Device Storage
Filo performs all file search and organization features strictly **on your local device** with zero outbound network requests. Local access scope differs by feature:
- **File search:** Indexes file and folder names (and basic file metadata) on local fixed drives readable by the current Windows account strictly on-device (no administrator elevation; search and run history disabled).
- **File organization:** Targets only the folder(s) you select, analyzing file names, document text previews (such as PDF, Office, and plain text), and local download origin metadata (`Zone.Identifier`) in memory on your PC for classification, duplicate detection, organization, and undo.
- **Reading text in images (OCR, optional, off by default):** Only when you turn it on, Filo reads text in screenshots and captures on your PC with the OCR built into Windows (Windows.Media.Ocr). The text is cached only under `%LOCALAPPDATA%\MoaFileReview` to speed up later scans.
- **On-device storage:** Application preferences, file-move/undo history, the app-scoped local search index (Everything instance), and WebView2 profile data are stored only on your PC under `%LOCALAPPDATA%\MoaFileReview` and `%LOCALAPPDATA%\com.downloadsorganizer.filo`.
- **Data removal:** You can delete all locally stored application data at any time by removing those directories or uninstalling Filo.

### 3. Third-Party Sharing and Network Activity
Because Filo collects no personal information, no data is shared with or sold to third parties. The application operates completely offline and makes no external network requests, with one exception: when you click **Download AI pack** under additional options, Filo downloads public library and model files from PyPI (files.pythonhosted.org) and npm (registry.npmjs.org). No file names, file contents, search terms or other user data are sent, and the model runs only on your PC.

### 4. Children's Privacy
Filo does not knowingly collect any personal information from anyone, including children under 13 (or the applicable age of consent in your jurisdiction).

### 5. Changes to This Policy
If we update this Privacy Policy, we will post the revised version in this file (`PRIVACY.md`) with an updated effective date.

### 6. Contact
If you have any questions about this Privacy Policy, please contact us via our official GitHub repository:
- GitHub Issues: https://github.com/downloads-organizer-team/Filo/issues
