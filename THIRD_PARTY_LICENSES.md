# Third-Party Licenses

루트 [MIT License](LICENSE)는 Filo 자체 소스 코드에 적용됩니다. `vendor/` 및 `desktop/assets/` 아래에 포함된 외부 바이너리·라이브러리·폰트·아이콘과 Windows 설치 파일에 동봉되는 런타임은 각 프로젝트의 원 라이선스를 따릅니다.

## 저장소에 포함된 구성 요소

| 구성 요소 | 버전 / 출처 | 라이선스 | 고지 파일 |
| --- | --- | --- | --- |
| **Everything** (+ **PCRE**) | 1.5.0.1424b x64 ([voidtools](https://www.voidtools.com/)) | MIT (Everything) · BSD-3-Clause (PCRE) | [vendor/everything/License.txt](vendor/everything/License.txt) |
| **Everything SDK** (`Everything3_x64.dll`) | 3.0.1.12 ([voidtools/everything_sdk3](https://github.com/voidtools/everything_sdk3/releases/tag/3.0.1.12)) | MIT | [vendor/Everything3-LICENSE.txt](vendor/Everything3-LICENSE.txt) |
| **pypdf** | 6.21.4 ([py-pdf/pypdf](https://github.com/py-pdf/pypdf), `vendor/pypdf.zip`) | BSD-3-Clause | [vendor/pypdf-LICENSE.txt](vendor/pypdf-LICENSE.txt) |
| **olefile** | 0.47 ([decalage2/olefile](https://github.com/decalage2/olefile), `vendor/olefile.zip`, HWP 미리보기 읽기) | BSD-2-Clause | [vendor/olefile-LICENSE.txt](vendor/olefile-LICENSE.txt) |
| **Pretendard** (`PretendardVariable.woff2`) | [orioncactus/pretendard](https://github.com/orioncactus/pretendard) | SIL Open Font License 1.1 | [desktop/assets/Pretendard-LICENSE.txt](desktop/assets/Pretendard-LICENSE.txt) |
| **Phosphor Icons** (`Phosphor.woff2`) | [phosphor-icons](https://phosphoricons.com/) | MIT | [desktop/assets/Phosphor-LICENSE.txt](desktop/assets/Phosphor-LICENSE.txt) |

## Windows 설치 파일 빌드 시 포함되는 런타임

`packaging/build_windows.py`로 Windows 설치본을 빌드할 때 아래 공식 런타임 ZIP이 함께 포함되며, 각 런타임의 원 라이선스 파일도 설치 폴더에 그대로 배포됩니다.

| 구성 요소 | 버전 / 출처 | 라이선스 | 설치본 내 고지 파일 |
| --- | --- | --- | --- |
| **Tauri v2** (+ Rust 크레이트) | 2.x ([tauri-apps/tauri](https://github.com/tauri-apps/tauri)) | MIT OR Apache-2.0 | `src-tauri/Cargo.toml` · `src-tauri/Cargo.lock` |
| **Microsoft Edge WebView2** (OS 시스템 런타임) | Evergreen Runtime (Windows 10/11 시스템 구성 요소) | Microsoft Software License Terms | 앱에 번들되지 않으며 OS 내장 런타임을 사용 |
| **Python (Windows embeddable)** | 3.13.14 ([python.org](https://www.python.org/downloads/release/python-31314/)) | Python Software Foundation License Version 2 (OpenSSL · SQLite · libffi 등 번들 구성 요소 고지 포함) | `python/LICENSE.txt` |

## 따로 내려받는 선택 구성 요소

| 구성 요소 | 용도 | 라이선스 |
|---|---|---|
| multilingual-e5-small-ko-v2 (ONNX int8, npm `@jee1/memento-embedding-e5-small-ko-v2` 1.0.0) | PC 안 AI 팩: 뜻이 같은 파일명 연결 | Apache-2.0 |
| numpy 2.5.5 · onnxruntime 1.32.0 · tokenizers 0.23.3 (Windows x64 wheel) | PC 안 AI 팩 실행 | BSD-3-Clause · MIT · Apache-2.0 |

## 참고 사항

- **Pretendard** 폰트 파일(`PretendardVariable.woff2`)은 SIL OFL 1.1 조건에 따라 단독으로 판매할 수 없으며, 수정·재배포 시 OFL 1.1과 원 저작권 고지를 유지해야 합니다.
- **PCRE** 및 **pypdf**의 BSD-3-Clause 조건에 따라 사전 서면 허가 없이 원 저작자·기여자의 이름을 파생 제품의 보증이나 홍보에 사용할 수 없습니다.
- **Everything** 엔진은 각 PC에서 앱 전용 로컬 인스턴스로만 실행됩니다. 중앙 색인을 공유하는 Everything Server 플러그인 운영 시 [voidtools 안내](https://www.voidtools.com/support/everything/everything_server/)를 별도로 확인하세요.
