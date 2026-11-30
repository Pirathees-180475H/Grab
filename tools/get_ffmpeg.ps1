# Downloads the official ffmpeg "essentials" build for Windows (gyan.dev, ~100 MB),
# checks its SHA-256, and copies ffmpeg.exe and ffprobe.exe into ..\bin\
#
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File tools\get_ffmpeg.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$bin = Join-Path $root "bin"
$url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
$work = Join-Path $env:TEMP ("grab-ffmpeg-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $work, $bin | Out-Null

try {
    $zip = Join-Path $work "ffmpeg.zip"
    Write-Host "Downloading $url ..."
    $ProgressPreference = "SilentlyContinue"   # makes Invoke-WebRequest much faster
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    $expected = (Invoke-WebRequest -Uri "$url.sha256" -UseBasicParsing).Content
    if ($expected -is [byte[]]) { $expected = [System.Text.Encoding]::ASCII.GetString($expected) }
    $expected = $expected.Trim().Split(" ")[0].ToLower()
    $actual = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
    if ($expected -ne $actual) { throw "Checksum mismatch (expected $expected, got $actual)" }
    Write-Host "Checksum OK. Extracting..."

    Expand-Archive -Path $zip -DestinationPath $work -Force
    foreach ($exe in "ffmpeg.exe", "ffprobe.exe") {
        $found = Get-ChildItem -Path $work -Recurse -Filter $exe | Select-Object -First 1
        if (-not $found) { throw "$exe not found in the archive" }
        Copy-Item $found.FullName (Join-Path $bin $exe) -Force
    }
    Write-Host "Done: ffmpeg.exe and ffprobe.exe are in $bin"
}
finally {
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
}
