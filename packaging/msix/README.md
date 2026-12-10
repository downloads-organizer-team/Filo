# Microsoft Store (MSIX) 아이콘 에셋 가이드

## 작업 표시줄 파란색 배경(`#0078D4`)이 생겼던 원인

Windows 10/11은 MSIX 앱의 `AppxManifest.xml`에 `BackgroundColor="transparent"`를 지정했더라도,
패키지에 **`Square44x44Logo.targetsize-*_altform-unplated.png`** 에셋과 이를 인덱싱한 **`resources.pri`**가 없으면
작업 표시줄·시작 메뉴 앱 목록에서 아이콘 뒤에 Windows 강조색(파란색) 사각 배경(plate)을 강제로 덧씌웁니다.

## 해결 방법 (다음 MS Store 제출 시 적용)

1. 최신 에셋 생성(이미 저장소의 `packaging/msix/Assets/`에 포함됨):
   ```powershell
   python -B -X utf8 packaging/msix/render_store_assets.py
   ```
2. MSIX 스테이징 폴더(`<msix-stage>`)에 `packaging/msix/Assets/` 전체를 복사하고 `AppxManifest.xml`을 배치합니다(`AppxManifest.template.xml` 참고, `Publisher`와 `Version`은 Partner Center 값 사용).
3. **`MakePri.exe`로 `resources.pri` 생성 (필수 — 이 단계를 빼면 `altform-unplated`가 인식되지 않습니다)**:
   ```powershell
   MakePri.exe createconfig /cf priconfig.xml /dq ko-KR /o
   MakePri.exe new /pr "<msix-stage>" /cf priconfig.xml /mn "<msix-stage>\AppxManifest.xml" /of "<msix-stage>\resources.pri" /o
   ```
4. `MakeAppx.exe`로 MSIX 패키징 후 Partner Center에 업로드:
   ```powershell
   MakeAppx.exe pack /d "<msix-stage>" /p "Filo-x64.msix" /o
   ```
