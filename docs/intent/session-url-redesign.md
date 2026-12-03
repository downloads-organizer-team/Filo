# Filo 세션·URL 구조 기반 분류 및 UI 단순화 설계 스펙

- **작성일**: 2026-12-03
- **브랜치**: `feat/multi-tier-organize`
- **상태**: 의도 확정 완료 · 구현 전 스펙 검토

---

## 1. 확정된 의도 (Statement of Intent)

- **Outcome (목표)**
  1. **UI 단순화 & 브라우저 확장 제거**: `파일 정리하기`에서 `묶는 기준` 라디오와 **브라우저 확장 프로그램 연동 전체**를 삭제한다. 메인에 **추천 범위(`엄격하게` / `균형` / `폭넓게`)**·정리할 폴더·중복 파일 정리(3단 세그먼트)를 두고, `추가 옵션` 토글 안에 **① `확장자별로만 정리`**(체크 시 다른 로직 없이 순수 확장자별 분류), **② `남은 파일 종류별 정리(Tier-4)`**(기본 OFF, ON/OFF), **③ `애매한 파일의 본문 일부 확인`**만 남긴다.
  2. **엔진 재설계**: **시간 세션 우선 + 범용 URL 구조 연관관계(도메인·세부 경로·쿼리 패턴 + 희소도) + 추천 범위별 가중치·4중 관문 연동**으로 분류 품질을 높인다.
- **User (대상)**: 다운로드·메신저 폴더에 연속 자료, 동반 부속 파일, 단독 파일이 섞여 쌓이는 일반 Windows 사용자(무모델 경량 앱).
- **Why now (배경)**: 기존 `download-settings.json`에 저장된 `"universal": true` 마이그레이션 누락으로 의도치 않게 종류별 폴더가 켜졌고, 시간 세션·세부 URL 구조 패턴·추천 범위별 가중치 연동 부재 및 불필요한 브라우저 확장 메뉴가 실사용 만족도를 떨어뜨리고 있다.
- **Success (성공 기준)**
  1. `추가 옵션`에서 `확장자별로만 정리`를 켤 때만 다른 로직 없이 순수 확장자별로 분류되고, `Tier-4(종류별)`는 기본 OFF(기존 설정 마이그레이션 포함)로 ON/OFF가 정확히 동작한다.
  2. 브라우저 확장 연동 UI·서비스·코드·문서가 완전히 제거되고, Windows 기본 `Zone.Identifier` 출처만으로 동작한다.
  3. 새 폴더 최소 3개 원칙은 고정하되, `추천 범위(엄격하게 / 균형 / 폭넓게)`가 실제 가중치·세션 시간창·4중 관문을 체감되게 조절해 `폭넓게`에서 유사도가 다소 낮아도 묶인다.
  4. 특정 사이트·파일명 하드코딩 없이 범용 URL 구조 연관관계(희소도 포함) + 시간 세션 우선(연속 번호 시간 분할, 동일 출처 집중 세션, 동반 부속 파일 흡수, 타 사이트 웹서핑 분리)으로 연속 시리즈와 동반 부속 파일이 자연스럽게 묶인다.
  5. 기존 사용자 설정 마이그레이션, 단위·일반화 테스트, 실데이터 읽기 전용 평가(`MANIFEST_OK`), 실제 Electron 앱 동작까지 누락 없이 검증한다.
- **Constraint (제약)**: 로컬 AI/외부 모델 없는 무모델 경량 유지, 새 폴더 최소 3개 고정, `main` 브랜치 및 원본 파일 무변경, 공개 저장소 개인 파일명·경로 노출 0건.
- **Out of scope (범위 밖)**: 2개짜리 소규모 새 폴더 생성, OCR/이미지 내용 인식, 특정 학교·특정 서비스(LMS 등) 전용 하드코딩, 브라우저 확장 유지, PR #2 자동 병합.

---

## 2. UI 단순화 · 설정 마이그레이션 · 브라우저 확장 제거

### 2.1 `<파일 정리하기>` 대화상자 구조 (`desktop/renderer.js`)
- **메인 영역** (`묶는 기준` 라디오 제거, 기본은 항상 관련 작업별 정리):
  1. **정리할 위치**: 선택 폴더 목록 + `폴더 추가`
  2. **추천 범위** (`#min-confidence`, `엄격하게 0.9` | `균형 0.7`(기본) | `폭넓게 0.5`) — `추가 옵션`에서 메인으로 승격 (`확장자별로만 정리` 체크 시 숨김/비활성)
  3. **정리할 폴더** (`#folder-mode`, `기존 폴더 활용` | `새 폴더로만 정리`)
  4. **중복 파일 정리** (`#dedupe-mode`, `안 함` | `휴지통 이동`(기본) | `영구 삭제`)
- **`<details id="extra-options"><summary>추가 옵션</summary>`** (기본 접힘):
  1. `확장자별로만 정리` (`#opt-extension`, 기본 OFF): 체크 시 작업별·세션·URL·Tier-4 로직을 전혀 실행하지 않고 순수 확장자별(`PDF`, `HWP`, `ZIP` 등)로만 분류한다. 체크 시 `#min-confidence`, `#opt-universal`, `#opt-deep`을 숨김/비활성 처리한다.
  2. `남은 파일을 종류별로 정리` (`#opt-universal`, Tier-4, 기본 OFF): ON/OFF 자유 전환.
  3. `애매한 파일의 본문 일부 확인` (`#opt-deep`, 기본 ON).

### 2.2 설정 파일 스키마 마이그레이션 (`organizer/files/storage.py`)
- `download-settings.json`에 `"settingsVersion": 2`를 도입한다.
- 기존 v1 파일(`settingsVersion` 키가 없거나 `< 2`)에 과거 기본값으로 저장된 `"universal": true`가 남아 있더라도, v2 로드 시 1회 `universal = False`로 초기화한다.
- 이후 사용자가 `추가 옵션`에서 명시적으로 `남은 파일을 종류별로 정리`를 체크하고 분석을 시작하면 `"settingsVersion": 2, "universal": true`로 저장되어 정상 유지된다.
- 기존 `"groupBy": "extension"` 값은 `#opt-extension` 체크 상태로 호환 유지한다.

### 2.3 브라우저 확장 프로그램 연동 제거
Windows NTFS ADS `Zone.Identifier`(`HostUrl`, `ReferrerUrl`)만으로 다운로드 출처를 수집하며, 브라우저 확장 연동 전체를 제거한다.
- **제거 대상**:
  - UI: `desktop/renderer.js`의 `bridge` 버튼·대화상자·액션 핸들러
  - 서비스: `organizer/desktop_service.py`의 `bridge` RPC 핸들러
  - 모듈·확장 파일: `capture_host.py`, `organizer/browser/` (`__init__.py`, `browser_bridge.py`, `capture_host.py`), `browser_extension/` 전체
  - 패키징: `packaging/build_windows.py`의 `browser_extension` / `capture_host.py` 포함 규칙, `packaging/windows.iss`의 `UnregisterBrowserBridge` 항목
  - 문서: `README.md`, `docs/analysis.md`, `docs/usage.md`, `CONTRIBUTING.md`의 브라우저 확장 안내

---

## 3. 범용 URL 구조 연관관계 설계 (특정 사이트/LMS 하드코딩 0건)

모든 HTTP/HTTPS `ReferrerUrl`과 `HostUrl`을 사이트 무관 범용 구조로 분해해 비교한다 (`organizer/analysis/url_origin.py` 또는 `similarity.py`).

### 3.1 URL 구조 분해
각 URL에서 다음 3요소를 추출한다:
1. **`host`**: 소문자 정규화 도메인 (예: `github.com`, `docs.example.org`, `files.example.net`).
2. **`path_segments`**: URL-decoded 경로 세그먼트 튜플 (`/` 분할, 공백·단순 파일명 제외).
3. **`query_items`**: 의미 있는 `(key, value)` 집합.
   - 일회성 토큰·뷰·추적 파라미터(`viewid`, `token`, `auth`, `sig`, `signature`, `expires`, `utm_*`, `fbclid`, `gclid`, `t`, `ts`, `nonce`, `state` 등)는 제외한다.
   - `id`, `path`, `folder`, `dir` 등의 쿼리 값이 `/a/b/c`처럼 경로 계층 문자열이면 이를 `path_segments`로 승격 분해한다. (클라우드 드라이브·저장소·게시판 등 어떤 서비스든 동일한 계층 비교 가능)

### 3.2 출처 희소도(DF) 자동 보정
코퍼스 내 전체 파일 수 $N$과 특정 URL 키 $k$를 공유하는 파일 수 $\mathrm{df}(k)$에 대해 희소도 계수를 계산한다:

$$\mathrm{specificity}(k) = \mathrm{clamp}\!\left(1.0 - \frac{\max(0, \mathrm{df}(k) - 20)}{\max(1, 0.15 N)},\; 0.15,\; 1.0\right)$$

- 3~20개 파일이 공유하는 구체적 프로젝트·게시판·폴더 페이지: `specificity ≈ 0.85 ~ 1.00` (강한 신호).
- 150~500개 파일이 공통으로 가진 대량 백업 폴더나 범용 메일/드라이브 루트: `specificity ≈ 0.15 ~ 0.30` (단독 그룹핑 불가, 타 사이트 분리 가드는 유지).

### 3.3 계층 URL 유사도 및 충돌 판정
- **호스트 충돌 (`url_conflict`)**: 두 파일 모두 `host`가 존재하고 `a.host != b.host`이면 `url_conflict = True`, `url_sim = 0.0`. **서로 다른 사이트에서 내려받은 파일은 시간 근접만으로 절대 묶지 않는다.**
- **같은 호스트 내 `url_sim(a, b) ∈ [0, 1]`**:
  - 정확히 같은 세부 페이지(`exact_page` 일치, 범용 루트 제외): `1.0 * specificity(page)`
  - 세부 페이지는 다르지만 공통 `path_segments` 접두사 길이 $L \ge 2$ (또는 $L \ge 1$이면서 공통 `query_items` ≥ 1):
    $$\min\!\left(0.85,\; 0.70 \cdot \frac{L}{\max(|P_a|, |P_b|)} + 0.20 \cdot J(Q_a, Q_b)\right) \cdot \mathrm{specificity}(\mathrm{prefix})$$
  - 호스트만 일치(공통 세부 경로·쿼리 없음): `0.10` (단독 묶임 불가, 보조 단서로만 사용).
- **동일 호스트 내 다른 구체적 프로젝트 페이지 충돌 (`same_host_page_conflict`)**: 같은 호스트이지만 두 파일 모두 구체적 페이지(`specificity >= 0.65`)를 가지면서 공통 경로 접두사가 없고(`L < 2`) 쿼리도 겹치지 않으면(예: `https://example.org/orgA/proj1` vs `https://example.org/orgB/proj2`), 집중 시간 세션 단독 묶임에서 분리한다.

---

## 4. 시간 세션 우선 + 연속 회차 시간 분할 + 동반 부속 파일 흡수

### 4.1 연속 회차 시간 세션 분할 (`features.py`)
- 순수 숫자 접두사 시리즈(`01_topic_a.pdf`..`06_topic_f.pdf`, `1. ...`, `1 ...`) 및 접두사 없는 명시적 회차(`chap.1`, `W01_...`)를 감지할 때, 폴더 전체 기간을 한 바구니에 합쳐 과거 날짜의 동번호 파일(예: 한 달 전 `03_other.pdf`)과 슬롯 충돌이 나지 않도록 **먼저 파일 시각(생성 시각 우선, 없으면 수정 시각)으로 정렬해 인접 간격 `<= series_gap`인 시간 세션으로 분할**한다.
- 각 시간 세션 내부에서 슬롯 번호 연속성(최소 3개, 갭 최대 2 허용)을 판정한다.
- 같은 시간 세션 안에서 3개 이상 연속 번호 + 동일 구분자·자릿수·확장자 패턴이 확인되면, 대량 백업 URL이거나 출처가 없더라도 연속 시리즈로 인정한다.

### 4.2 다단계 시간 근접 점수 (`similarity.py`)
기존 24시간 단일 계단(`+0.04`)을 아래 5단계로 세분화한다 (`created` 우선, 없으면 `modified`):

| 시간 간격 ($\Delta t$) | `timing` 점수 | 의미 |
| --- | ---: | --- |
| `<= 3분 (180s)` | `1.00` | 집중 다운로드 버스트 |
| `<= 15분 (900s)` | `0.75` | 단일 작업 세션 |
| `<= 3시간 (10,800s)` | `0.45` | 반나절 연속 작업 |
| `<= 24시간 (86,400s)` | `0.20` | 같은 날 |
| `> 24시간` | `0.00` | 시간 무관 |

- **대량 일괄 복사 잡음 감쇠**: 전체 코퍼스에서 같은 1분 버킷에 파일이 `40개 이상` 몰려 있으면(예: 백업·압축 해제 일괄 복사) 순수 시간 버스트 가산을 비활성화해 무관한 대량 파일이 한꺼번에 뭉치는 현상을 방지한다.

### 4.3 세션 우선형 집중 다운로드 묶음 + 타 사이트 웹서핑 가드
- **조건**: 같은 폴더 + `url_conflict == False` + `same_host_page_conflict == False` + 대량 복사 잡음 아님 + 인접 파일 간격 `<= burst_gap`으로 3개 이상 연속 수신된 세션.
- **효과**: 세션 내 파일 쌍에 프로필별 `session_floor`를 적용해, 파일명 단어가 겹치지 않더라도 하나의 작업 세션으로 군집화한다.
- **웹서핑 우연 묶임 차단**: 서로 다른 사이트(`siteA.com`, `siteB.com`, `siteC.com`)에서 1~2분 안에 내려받은 무관한 파일은 `url_conflict == True`로 즉시 차단되어 절대 묶이지 않는다.

### 4.4 시리즈·작업 묶음 내 동반 부속 파일 흡수 (`refinement.py` / 후처리)
- 1차 군집화로 형성된 명확한 묶음(예: `W01_intro.pdf`..`W10_final.pdf` 시리즈)의 시간 구간 `[t_min - companion_pad, t_max + companion_pad]` 안에 저장된 미분류 파일(예: `resources.zip`, `assets.unitypackage`, `guide.pdf`)이 다음 조건을 모두 만족하면 해당 묶음에 동반 파일로 합류시킨다:
  1. 같은 원본 폴더
  2. `url_conflict == False` 및 `same_host_page_conflict == False`
  3. 대량 복사 잡음 버킷 아님
  4. 다른 명확한 묶음과 시간 구간이 겹쳐 경합하지 않음 (단일 최적 묶음에만 합류)

---

## 5. `추천 범위` 3단계 가중치 및 4중 관문 연동표

- **고정 원칙**: 새 폴더 최소 고유 파일 수 = **3개 고정** (전 단계 동일).
- **단조성 보장**: `엄격하게 (0.9)` ≤ `균형 (0.7)` ≤ `폭넓게 (0.5)` 순으로 추천 묶임 수가 단조 증가하도록 설계하며, API 호환을 위해 `minConfidence` 저장값은 `0.9 / 0.7 / 0.5`(0.0~1.0, 0.1 단위 검증 유지)를 그대로 사용한다.

| 파라미터 | 엄격하게 (`0.9`) | 균형 (`0.7`, 기본) | 폭넓게 (`0.5`) |
| --- | ---: | ---: | ---: |
| 군집 병합 컷오프 (`cutoff`) | `0.62` | `0.54` | `0.44` |
| 적합도 하한 (`affinity_floor`) | `0.62` | `0.52` | `0.42` |
| 최종 신뢰도 하한 (`min_confidence`) | `0.90` | `0.70` | `0.50` |
| 차점 격차 (`gap` / 경쟁 `runner>=0.60`) | `0.12 / 0.24` | `0.07 / 0.18` | `0.04 / 0.10` |
| 새 폴더 최소 파일 수 | **3 (고정)** | **3 (고정)** | **3 (고정)** |
| 보조 맥락(URL·시간·회차·폴더) 가중치 배율 | `0.80×` | `1.00×` | `1.30×` |
| 희귀 주제어 보강 최소 `lex` | `0.45` | `0.30` | `0.20` |
| 연속 회차 시간 세션 간격 (`series_gap`) | `1시간` | `4시간` | `24시간` |
| 집중 다운로드 세션 간격 (`burst_gap`) | `90초` (동반만) | `180초 (3분)` | `420초 (7분)` |
| 집중 세션 단독 묶음 (`session_floor`) | OFF (`0.00`) | ON (`0.68`, 동일 URL `0.76`) | ON (`0.72`, 동일 URL `0.78`) |
| 동반 부속 파일 흡수 여백 (`companion_pad`) | `60초` | `180초 (3분)` | `420초 (7분)` |

---

## 6. 검증 계획 (기존 검증 구멍 재발 방지)

1. **기존 설정 파일 마이그레이션 검증 (단위 + 실제 Electron)**
   - `settingsVersion` 없는 v1 `download-settings.json`에 `"universal": true`가 들어있는 상태에서 앱 실행 시 `universal`이 자동으로 `False`가 되어 종류별 폴더(`문서`, `압축 파일` 등)가 뜨지 않음을 검증.
   - 사용자가 `추가 옵션`에서 `남은 파일을 종류별로 정리`를 명시적으로 켠 뒤 재실행하면 `settingsVersion: 2`로 정상 유지됨을 검증.
2. **범용성·오버피팅 방지 단위 테스트**
   - 기존 `tests/test_generalization.py` 5/5 (오병합 0 · 미병합 0 · 제목 100%) 100% 통과 유지.
   - 신규 `tests/test_session_and_url_structure.py`:
     - 연속 번호 시리즈 시간 세션 분할 (한 달 전 동번호 파일과 충돌 없이 `01_topic_a.pdf`~`06_topic_f.pdf` 6개 묶임).
     - `W01_intro.pdf`~`W10_final.pdf` + 2분 세션 내 끼어든 `resources.zip`, `assets.unitypackage`, `guide.pdf` 1개 폴더 합류.
     - 서로 다른 3개 사이트(`siteA.example`, `siteB.example`, `siteC.example`)에서 1분 내 웹서핑으로 받은 무관한 파일 3개 분리 유지.
     - 동일 사이트 하위 경로 계층(`/org/projA/v1`, `/org/projA/v2`) vs 다른 프로젝트(`/org/projB/v1`) 구분 및 대량 백업 URL 희소도 감쇠.
     - `엄격(0.9)` ≤ `균형(0.7)` ≤ `폭넓게(0.5)` 단조성 및 전 단계 새 폴더 최소 3개 고정.
     - `확장자별로만 정리` ON 시 순수 확장자별 분류, OFF 시 작업별 + `Tier-4` ON/OFF 독립 동작.
3. **실데이터 읽기 전용 평가 (`MANIFEST_OK`)**
   - `엄격(0.9)` / `균형(0.7)` / `폭넓게(0.5)` 3단계 × `new`/`reuse` 전체 측정.
   - 필드 단위 매니페스트 변경 0건(`MANIFEST_OK`), Warm 소요 시간 ≤ 1.5× 기준선.
   - 신규 묶음 50개 무작위 표본 정밀도 감사 (목표 ≥ 88%).
4. **Electron E2E & 프라이버시 감사**
   - `tests/desktop_smoke.py` + 격리 샌드박스 Playwright E2E (신규 UI 구조, 브라우저 확장 메뉴 제거, v1 설정 마이그레이션 실실행, `PAGE_ERRORS=[]`, `CONSOLE_ERRORS=[]`).
   - `git diff main` 프라이버시 감사 `PRIVACY_HITS=0`.
