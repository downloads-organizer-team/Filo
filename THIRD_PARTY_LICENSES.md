# Third-Party Licenses

Filo 본체 코드는 [MIT License](LICENSE)로 배포됩니다. 다만 저장소 및 Windows 설치 파일에 포함된 외부 구성 요소와 런타임은 각 프로젝트의 원 라이선스를 따릅니다.

## 저장소에 포함된 구성 요소

| 구성 요소 | 버전 / 출처 | 라이선스 | 고지 파일 |
| --- | --- | --- | --- |
| **Everything** (+ **PCRE**) | 1.5.0.1424b x64 ([voidtools](https://www.voidtools.com/)) | MIT (Everything) · BSD-3-Clause (PCRE) | [vendor/everything/License.txt](vendor/everything/License.txt) |
| **Everything SDK** (`Everything3_x64.dll`) | 3.0.1.12 ([voidtools/everything_sdk3](https://github.com/voidtools/everything_sdk3/releases/tag/3.0.1.12)) | MIT | [vendor/Everything3-LICENSE.txt](vendor/Everything3-LICENSE.txt) |
| **pypdf** | vendored archive (`vendor/pypdf.zip`) | BSD-3-Clause | [vendor/pypdf-LICENSE.txt](vendor/pypdf-LICENSE.txt) |
| **Pretendard** (`PretendardVariable.woff2`) | [orioncactus/pretendard](https://github.com/orioncactus/pretendard) | SIL Open Font License 1.1 | [desktop/assets/Pretendard-LICENSE.txt](desktop/assets/Pretendard-LICENSE.txt) |
| **Phosphor Icons** (`Phosphor.woff2`) | [phosphor-icons](https://phosphoricons.com/) | MIT | [desktop/assets/Phosphor-LICENSE.txt](desktop/assets/Phosphor-LICENSE.txt) |

## Windows 설치 파일 빌드 시 포함되는 런타임

[packaging/build_windows.py](packaging/build_windows.py)로 Windows 설치본을 빌드할 때 아래 공식 런타임 ZIP이 함께 포함되며, 각 런타임의 원 라이선스 파일도 설치 폴더에 그대로 배포됩니다.

| 구성 요소 | 버전 / 출처 | 라이선스 | 설치본 내 고지 파일 |
| --- | --- | --- | --- |
| **Electron** (+ Chromium, Node.js) | 45.3.3 ([electron/electron](https://github.com/electron/electron/releases/tag/v45.3.3)) | MIT (Electron) · Chromium/Node.js 각 오픈소스 라이선스 | `runtime/LICENSE`, `runtime/LICENSES.chromium.html` |
| **Python (Windows embeddable)** | 3.13.14 ([python.org](https://www.python.org/downloads/release/python-31314/)) | Python Software Foundation License Version 2 | `python/LICENSE.txt` |

## 참고 사항

- **Pretendard** 폰트 파일(`PretendardVariable.woff2`)은 SIL OFL 1.1 조건에 따라 단독으로 판매할 수 없으며, 수정·재배포 시 OFL 1.1과 원 저작권 고지를 유지해야 합니다.
- **PCRE** 및 **pypdf**의 BSD-3-Clause 조건에 따라 사전 서면 허가 없이 원 저작자·기여자의 이름을 파생 제품의 보증이나 홍보에 사용할 수 없습니다.
- **Everything** 엔진은 각 PC에서 앱 전용 로컬 인스턴스로만 실행됩니다. 중앙 색인을 공유하는 Everything Server 플러그인 운영 시 [voidtools 안내](https://www.voidtools.com/support/everything/everything_server/)를 별도로 확인하세요.
