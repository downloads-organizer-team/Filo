@echo off
if exist "%~dp0Filo.exe" (
  start "" "%~dp0Filo.exe"
  exit /b
)
if exist "%~dp0src-tauri\target\release\Filo.exe" (
  start "" "%~dp0src-tauri\target\release\Filo.exe"
  exit /b
)
if exist "%~dp0src-tauri\target\debug\Filo.exe" (
  start "" "%~dp0src-tauri\target\debug\Filo.exe"
  exit /b
)
pushd "%~dp0" || exit /b 1
cargo run --manifest-path "%~dp0src-tauri\Cargo.toml"
set "organizer_exit=%errorlevel%"
popd
exit /b %organizer_exit%
