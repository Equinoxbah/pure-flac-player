@echo off
REM ============================================================
REM  FLAC Player - one-click build
REM  Output: dist\FLAC Player\FLAC Player.exe
REM
REM  可用环境变量指定解释器（解释器必须已装 PySide6/numpy/PyInstaller/Pillow）：
REM      set FLACPY=D:\Python\Python314\python.exe
REM ============================================================
setlocal
cd /d "%~dp0.."

set NAME=FLAC Player

REM ---- 选一个装了依赖的 Python 解释器 ----
if not "%FLACPY%"=="" goto :havepy
for %%P in ("D:\Python\Python314\python.exe") do if exist %%P set "FLACPY=%%~P"
if not "%FLACPY%"=="" goto :havepy
set "FLACPY=python"
:havepy
echo Using Python: %FLACPY%
"%FLACPY%" -c "import PySide6, numpy, PyInstaller" 2>nul
if errorlevel 1 (
    echo *** 该 Python 缺少 PySide6 / numpy / PyInstaller，请设置 FLACPY 指向正确的解释器 ***
    goto :err
)

echo [1/3] generating icon...
"%FLACPY%" tools\make_icon.py
if errorlevel 1 goto :err

echo [2/3] cleaning old output...
if exist "dist\%NAME%" rmdir /s /q "dist\%NAME%"
if exist "build\lfac" rmdir /s /q "build\lfac"

echo [3/3] building...
"%FLACPY%" -m PyInstaller --noconfirm --clean --onedir --windowed --distpath "dist" --workpath "build\lfac" --specpath "build" --name "%NAME%" --paths "." --icon "%~dp0..\build\app.ico" --hidden-import soundfile --hidden-import sounddevice --hidden-import soxr --hidden-import mutagen --hidden-import mutagen.flac --hidden-import mutagen.mp3 --hidden-import mutagen.mp4 --hidden-import mutagen.oggvorbis --hidden-import mutagen.wave --hidden-import mutagen.aiff --hidden-import mutagen.monkeysaudio --hidden-import mutagen.wavpack --hidden-import flacplayer.lyrics --hidden-import flacplayer.lyricswidget --hidden-import flacplayer.fileassoc --hidden-import zhconv --collect-data zhconv --collect-data soundfile --collect-data sounddevice --exclude-module tkinter --exclude-module matplotlib --exclude-module scipy --exclude-module pandas --exclude-module cv2 --exclude-module gradio --exclude-module pytest --exclude-module _pytest --exclude-module scrapy --exclude-module twisted --exclude-module boto3 --exclude-module botocore --exclude-module flask --exclude-module fastapi --exclude-module sqlalchemy --exclude-module litellm --exclude-module openai --exclude-module transformers --exclude-module tokenizers --exclude-module onnxruntime --exclude-module numba --exclude-module llvmlite --exclude-module sympy --exclude-module skimage --exclude-module imageio --exclude-module pymupdf --exclude-module fitz --exclude-module reportlab --exclude-module docx --exclude-module pptx --exclude-module openpyxl --exclude-module xlsxwriter --exclude-module lxml --exclude-module bs4 --exclude-module torch run.py
if errorlevel 1 goto :err

echo.
echo ============================================================
echo  Build OK: dist\%NAME%\%NAME%.exe
echo ============================================================
exit /b 0

:err
echo.
echo *** BUILD FAILED ***
exit /b 1
