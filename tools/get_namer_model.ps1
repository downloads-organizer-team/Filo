# Download the optional folder-name model (Qwen2.5-0.5B-Instruct, ONNX int8, about 0.5 GB)
# into models\namer\. It runs on onnxruntime, the same runtime as the on-device embedding model,
# so Windows Smart App Control does not block it (unlike llama.cpp's unsigned DLL).
# Usage (from the Filo folder):  powershell -ExecutionPolicy Bypass -File tools\get_namer_model.ps1
# For an installed Filo, add -User to save it in %LOCALAPPDATA%\MoaFileReview\Models\namer.
param([switch]$User)
$ErrorActionPreference = "Stop"
$base = "https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct/resolve/main"
$target = if ($User) { Join-Path $env:LOCALAPPDATA "MoaFileReview\Models\namer" } else { Join-Path $PSScriptRoot "..\models\namer" }
New-Item -ItemType Directory -Force $target | Out-Null
$files = @("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json", "onnx/model_quantized.onnx")
foreach ($file in $files) {
    $out = Join-Path $target (Split-Path $file -Leaf)
    if (Test-Path $out) { Write-Host "있음: $file"; continue }
    Write-Host "받는 중: $file"
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest "$base/$file" -OutFile $out
}
Write-Host "완료: $target"
