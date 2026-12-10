# Read text from images with the OCR engine built into Windows 10/11 (Windows.Media.Ocr).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File ocr_windows.ps1 <input.json> <output.json>
# input.json : ["C:\\path\\a.png", ...]   output.json : {"engine": "...", "results": {"path": "text" | null}}
param([string]$InputPath, [string]$OutputPath)
$ErrorActionPreference = "Stop"
$out = @{ engine = ""; error = ""; results = @{}; errors = @{} }
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq "AsTask" -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    function Await($operation, [Type]$type) {
        $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
        $task.Wait(-1) | Out-Null
        $task.Result
    }
    [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
    [Windows.Storage.FileAccessMode, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
    [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
    [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime] | Out-Null

    $korean = [Windows.Globalization.Language]::new("ko")
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($korean)) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($korean)
    } else {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    }
    if ($null -eq $engine) { throw "no-language" }
    $out.engine = "windows:" + $engine.RecognizerLanguage.LanguageTag
    # The Korean recognizer misreads English-only screens ("r" as "「"); keep an English one for those.
    $english = $null
    $en = [Windows.Globalization.Language]::new("en-US")
    if ($engine.RecognizerLanguage.LanguageTag -notlike "en*" -and [Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($en)) {
        $english = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($en)
        if ($english) { $out.engine += "+en" }
    }
    $limit = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension

    $paths = [System.IO.File]::ReadAllText($InputPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    foreach ($path in $paths) {
        $text = $null
        $step = "open"
        try {
            $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
            $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
            try {
                $step = "decode"
                $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
                if ($decoder.PixelWidth -le $limit -and $decoder.PixelHeight -le $limit) {
                    # OCR accepts 8-bit BGRA; PNG screenshots often decode as RGBA or 16-bit.
                    $step = "bitmap"
                    $bitmap = Await ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                        [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
                    $step = "recognize"
                    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
                    $text = ($result.Lines | ForEach-Object { $_.Text }) -join "`n"
                    # Read again in English only when the Korean pass saw Latin letters but almost no Hangul,
                    # so photos without any text are not recognized twice.
                    if ($english -and ([regex]::Matches($text, "[\uAC00-\uD7A3]")).Count -lt 3 -and
                        ([regex]::Matches($text, "[A-Za-z]")).Count -ge 6) {
                        $step = "recognize-en"
                        $second = Await ($english.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
                        $text = ($second.Lines | ForEach-Object { $_.Text }) -join "`n"
                    }
                    $bitmap.Dispose()
                }
            } finally { $stream.Dispose() }
        } catch {
            $text = $null
            $inner = $_.Exception
            while ($inner.InnerException) { $inner = $inner.InnerException }
            $out.errors[$path] = $step + ": " + $inner.Message
        }
        $out.results[$path] = $text
    }
} catch {
    $out.error = $_.Exception.Message
}
[System.IO.File]::WriteAllText($OutputPath, ($out | ConvertTo-Json -Depth 4 -Compress), (New-Object System.Text.UTF8Encoding($false)))
