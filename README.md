<p align="center">
  <img src="icons/3x/brand.png" alt="" width="80" height="80">
</p>

<h1 align="center">Filo</h1>

<p align="center">
  쌓여 있는 다운로드 폴더와 작업 파일, 찾기부터 정리까지 Filo로 끝내세요.<br>
  함께 쓴 파일끼리 알아서 묶어 주거나 확장자별로 나누고, 잘못 옮겨도 바로 되돌릴 수 있습니다.
</p>

<p align="center">
  <a href="https://github.com/downloads-organizer-team/Filo/releases/download/v1.3.2/Filo-1.3.2-Setup-x64.exe"><img src="https://img.shields.io/badge/Windows_x64_Setup-v1.3.2-6854D5?style=for-the-badge&amp;labelColor=343247" alt="Filo v1.3.2 Windows x64 설치 파일 받기"></a>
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
3. **옮기기** 추천 폴더를 펼쳐 파일을 확인하고 제외할 항목의 체크를 해제하세요. **이동 경로 미리보기**에서 목적지를 살핀 뒤 이동할 수 있으며, 이동·되돌리기 중 실시간 예상 소요 시간과 **작업 취소하기**(실행 중 취소 시 자동 원위치 복구)를 지원합니다. 옮긴 파일은 **이동 되돌리기** 또는 **최근 정리**에서 복원할 수 있습니다.

설정에서 화면과 글자 크기(작게·보통·크게), 테마(시스템·라이트·다크)를 바꿀 수 있습니다.

## 어떤 파일을 함께 묶나요?

**다시 찾을 때 함께 필요한 파일을 다계층으로 정리합니다.**

1. **중복 사본 정리 (SHA-256)** 내용이 바이트 단위로 완전히 같은 파일은 대표 원본 1개만 남기고 사본을 **중복 사본** 묶음으로 모아 정리 실행 시 함께 처리합니다(**파일 정리하기**에서 `안 함` · `휴지통 이동`(기본) · `영구 삭제` 선택).
2. **기존 폴더 활용** `기존 폴더 활용`이 켜져 있으면 선택한 위치의 기존 폴더명과 보관 파일 패턴을 비교해 관련 파일을 기존 폴더에 이어서 넣습니다.
3. **관련 작업별 묶음** 파일명·연속 회차(`1주차`, `ch01`, `챕터`/`장`, `01_~06_`, `1 2 3 ...`)·다운로드 출처 페이지를 함께 비교해 같은 작업에 쓰인 자료를 한 폴더로 추천합니다. 근거가 부족한 단독 파일은 억지로 묶지 않고 미분류로 남깁니다.
4. **사진 위치별 추천** 기존 작업 묶음에 들어가지 않은 사진에 촬영 시각과 GPS가 모두 남아 있으면, 같은 지역에서 7일 이내 찍은 고유 사진 3장 이상을 `서울 사진`처럼 지역명 폴더로 제안합니다. 현재는 국내 주요 도시 중심 반경 15km만 로컬에서 판별하며, 지역을 확인할 수 없거나 촬영 시각이 없는 사진은 이 단계에서 이동하지 않습니다. JPEG·PNG·HEIC·HEIF의 EXIF 메타데이터를 읽으며, HEIC/HEIF의 EXIF가 파일 앞 1MiB 밖에 있으면 판독하지 못할 수 있습니다. 좌표는 외부로 보내거나 저장하지 않습니다.
5. **남은 파일 종류별 정리 (선택)** `추가 옵션`에서 **남은 파일을 종류별로 정리**(기본 꺼짐)를 켜면 작업 묶음·위치별 추천 근거가 없는 나머지 파일도 설치 파일·압축 파일·스크린샷·이미지·문서 등 보편적 종류 폴더로 함께 분류할 수 있습니다.

새 폴더를 만들려면 서로 다른 파일이 최소 세 개 필요하고, 기존 폴더에는 한 개도 추가할 수 있습니다. 실제로 이동하거나 정리할 항목은 사용자가 트리에서 체크로 결정합니다. [예제 파일로 연습하기](demo.zip)

## 앱 구조

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/filo-stack-dark.png">
  <img src="docs/filo-stack.png" alt="오프라인 CSP가 적용된 Electron 화면이 JSON 표준 입출력으로 Python 데스크톱 서비스에 요청하면, Everything 1.5 SDK가 NTFS 색인으로 파일명을 검색하고 정리 엔진이 URL·시간 세션·pypdf와 SQLite 피드백을 반영해 묶음을 추천하며, 중복·이동 계층이 병렬 SHA-256과 WAL·JSON 이력으로 안전하게 이동·복원합니다.">
</picture>

검색과 정리는 외부 서버 통신 없이 Windows PC 내부에서만 실행됩니다(CSP `connect-src 'none'`). Everything 1.5 SDK가 NTFS 파일명 색인을 조회하고, Python 정리 엔진이 선택한 위치의 파일명·연속 회차·저장 시각·Windows `Zone.Identifier` 출처와 SQLite 분류 피드백을 비교하며, 병렬 SHA-256 중복 정리와 Append-only WAL(`.wal`)·JSON 이력으로 중도 취소 롤백과 되돌리기를 보장합니다. [검색 설계](docs/search.md) · [정리 알고리즘](docs/analysis.md) · [구조도 제작 도구](https://github.com/caru-ini/stack-diagram)

## 소스에서 실행

Windows x64에서 Python 3.13, Node.js 22.12 이상과 npm을 준비하고 저장소 루트에서 실행하세요.

```powershell
npx.cmd --yes electron@45.3.3 ./desktop
```

전체 테스트는 `python -B -X utf8 -m unittest discover`로 실행합니다. [개발 및 설치 파일 빌드](CONTRIBUTING.md) · [사용 가이드](docs/usage.md)

## 라이선스

Filo는 [MIT License](LICENSE)로 배포됩니다. 함께 포함된 외부 구성 요소 및 런타임 라이선스는 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)에서 확인할 수 있습니다.
