@echo off
rem Builds dist\Grab.exe: a single-file Windows app with ffmpeg bundled inside.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 ( echo Python 3.11+ is required. & exit /b 1 )
)
set "PY=.venv\Scripts\python.exe"

echo Installing dependencies...
"%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt || exit /b 1

if not exist "bin\ffmpeg.exe" goto :noffmpeg
if not exist "bin\ffprobe.exe" goto :noffmpeg

echo Making icon...
"%PY%" tools\make_icon.py || exit /b 1

echo Building Grab.exe (this takes a few minutes)...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name Grab ^
    --icon assets\app.ico ^
    --add-data "assets;assets" ^
    --add-binary "bin\ffmpeg.exe;." ^
    --add-binary "bin\ffprobe.exe;." ^
    --collect-submodules yt_dlp ^
    --collect-all curl_cffi ^
    main.py || exit /b 1

echo.
echo Done: %cd%\dist\Grab.exe
exit /b 0

:noffmpeg
echo bin\ffmpeg.exe and bin\ffprobe.exe are missing.
echo Run:  powershell -ExecutionPolicy Bypass -File tools\get_ffmpeg.ps1
exit /b 1
