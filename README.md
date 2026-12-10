<p align="center">
  <img src="icons/3x/brand.png" alt="" width="80" height="80">
</p>

<h1 align="center">Filo</h1>

<p align="center">
  쌓여 있는 다운로드 폴더와 작업 파일, 찾기부터 정리까지 Filo로 끝내세요.<br>
  함께 쓴 파일끼리 알아서 묶어 주거나 확장자별로 나누고, 잘못 옮겨도 바로 되돌릴 수 있습니다.
</p>

<p align="center">
  <a href="https://github.com/downloads-organizer-team/Filo/releases/download/v1.4.0/Filo-1.4.0-Setup-x64.exe"><img src="https://img.shields.io/badge/Windows_x64_Setup-v1.4.0-6854D5?style=for-the-badge&amp;labelColor=343247" alt="Filo v1.4.0 Windows x64 설치 파일 받기"></a>
</p>
<p align="center">
  <a href="#빠른-시작">빠른 시작</a> ·
  <a href="docs/usage.md">사용 가이드</a> ·
  <a href="#앱-구조">앱 구조</a> ·
  <a href="https://github.com/downloads-organizer-team/Filo/issues">이슈</a>
</p>

![Filo에서 추천 묶음을 펼쳐 원래 폴더와 이동할 위치를 확인하는 화면](docs/review-workspace.png)

## 빠른 시작

1. **찾기** 설치 후 시작 메뉴에서 **Filo**를 열고 이름 일부를 입력하세요. 결과 행을 한 번 누르면 수정한 날짜와 전체 경로가 보입니다. 이름을 두 번 누르면 파일이나 폴더가 열립니다.
2. **묶기** **파일 정리하기**에서 정리할 위치와 **추천 범위**(엄격하게·균형·폭넓게)를 고르고 **분석 시작**을 누르세요. 기본 설정은 관련 작업별 **균형**입니다. 같은 형식의 파일만 모으고 싶으면 **추가 옵션 → 확장자별로만 정리**를 켜세요.
3. **옮기기** 추천 폴더를 펼쳐 파일을 확인하고 제외할 항목의 체크를 해제하세요. **파일 이동**을 누르면 현재 체크한 항목이 반영된 확인 창에서 목적지를 먼저 살핀 뒤 이동을 시작하며, 이동·되돌리기 중 실시간 예상 소요 시간과 **작업 취소하기**(실행 중 취소 시 자동 원위치 복구)를 지원합니다. 옮긴 파일은 **이동 되돌리기** 또는 **최근 정리**에서 복원할 수 있습니다.

설정에서 화면과 글자 크기(작게·보통·크게), 테마(시스템·라이트·다크)를 바꿀 수 있습니다.

## 어떤 파일을 함께 묶나요?

**다시 찾을 때 함께 필요한 파일을 다계층으로 정리합니다.**

1. **중복 사본 정리 (SHA-256)** 내용이 바이트 단위로 완전히 같은 파일은 대표 원본 1개만 남기고 사본을 **중복 사본** 묶음으로 모아 정리 실행 시 함께 처리합니다(**파일 정리하기**에서 `안 함` · `휴지통 이동`(기본) · `영구 삭제` 선택).
2. **기존 폴더 활용** `기존 폴더 활용`이 켜져 있으면 선택한 위치의 기존 폴더명과 보관 파일 패턴을 비교해 관련 파일을 기존 폴더에 이어서 넣습니다.
3. **관련 작업별 묶음** 파일명·연속 회차(`1주차`, `ch01`, `챕터`/`장`, `01_~06_`, `1 2 3 ...`)·다운로드 출처 페이지를 함께 비교해 같은 작업에 쓰인 자료를 한 폴더로 추천합니다. 근거가 부족한 단독 파일은 억지로 묶지 않고 미분류로 남깁니다.
4. **남은 파일 종류별 정리 (선택)** `추가 옵션`에서 **남은 파일을 종류별로 정리**(기본 꺼짐)를 켜면 작업 묶음 근거가 없는 나머지 파일도 설치 파일·압축 파일·스크린샷·이미지·문서 등 보편적 종류 폴더로 함께 분류할 수 있습니다.

새 폴더를 만들려면 서로 다른 파일이 최소 세 개 필요하고, 기존 폴더에는 한 개도 추가할 수 있습니다. 실제로 이동하거나 정리할 항목은 사용자가 트리에서 체크로 결정합니다. [예제 파일로 연습하기](demo.zip)

## 앱 구조

![Filo v1.4.0 시스템 아키텍처 구조도: 프론트엔드·데스크톱 셸(WebView2 UI와 5.7 MiB Tauri v2 Rust 셸), 백엔드 코어(Python 3.13 데스크톱 서비스, Everything 1.5 SDK, 정리 엔진, 중복·이동 계층), Windows OS·로컬 저장소(NTFS, SQLite 분류 피드백 DB, WAL·JSON 복원 이력)](docs/filo-stack.png)

Filo v1.4는 **프론트엔드·셸 → 백엔드 코어 → OS·로컬 저장소**의 3계층으로 구성되며, 외부 서버 통신 없이 Windows PC 내부에서만 실행됩니다(Tauri v2 인프로세스 IPC 전용 CSP, 외부 네트워크 차단).

- **프론트엔드 · 데스크톱 셸 (`desktop/`, `src-tauri/`)** — OS 내장 Microsoft Edge WebView2 위에서 순수 HTML·CSS·JS 화면이 동작하고, 약 5.7 MiB 크기의 경량 Tauri v2(Rust) 셸이 창 관리·Win32 파일 아이콘 추출·파일 열기·폴더 선택을 처리합니다.
- **백엔드 코어 (`organizer/`)** — Python 3.13 데스크톱 서비스가 JSON 표준 입출력(`stdin/stdout`)으로 요청을 받아 Everything 1.5 SDK 실시간 색인 검색, 파일명·연속 회차·시간 세션·`Zone.Identifier` 출처·`pypdf`/ZIP 분석, 병렬 SHA-256 중복 정리와 중도 취소 롤백을 수행합니다.
- **Windows OS · 로컬 저장소 (`%LOCALAPPDATA%\MoaFileReview`)** — Windows NTFS 파일 시스템과 휴지통, SQLite 분류 피드백 DB(`feedback.sqlite3`), Append-only WAL(`.wal`)·JSON 복원 이력(`History/`)을 기기 내부에만 보관합니다.

[검색 설계](docs/search.md) · [정리 알고리즘](docs/analysis.md) · [아키텍처·검증 가이드](docs/file-organizing.html)

## 소스에서 실행

Windows 10(2004+)/11 x64에서 Python 3.13+, Rust 툴체인(`cargo`), Microsoft Edge WebView2 런타임을 준비하고 저장소 루트에서 실행하세요.

```powershell
cargo run --manifest-path src-tauri/Cargo.toml
```

Windows 10 구형 환경에 WebView2 런타임이 없는 경우 [Microsoft Edge WebView2 Evergreen 런타임](https://go.microsoft.com/fwlink/p/?LinkId=2124703) 설치가 필요합니다.

전체 테스트는 `python -B -X utf8 -m unittest discover`로 실행합니다. [개발 및 설치 파일 빌드](CONTRIBUTING.md) · [사용 가이드](docs/usage.md)

## 라이선스

Filo는 [MIT License](LICENSE)로 배포됩니다. 함께 포함된 외부 구성 요소 및 런타임 라이선스는 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)에서 확인할 수 있습니다.
