@echo off
REM ============================================================
REM  FLAC Player - build the single-file installer
REM
REM  Steps:  build_exe.bat  ->  ISCC installer\pureflac.iss
REM  Output: dist\installer\PureFLAC-Setup-1.0.0.exe
REM
REM  可选环境变量：
REM      set FLACPY=D:\Python\Python314\python.exe
REM      set ISCC="C:\path\to\ISCC.exe"
REM ============================================================
setlocal
cd /d "%~dp0.."

REM ---- 1) 先打包程序 ----
call "%~dp0build_exe.bat"
if errorlevel 1 goto :err
if not exist "dist\FLAC Player\FLAC Player.exe" (
    echo *** 没找到 dist\FLAC Player\FLAC Player.exe ***
    goto :err
)

REM ---- 2) 找 ISCC.exe ----
if not "%ISCC%"=="" goto :haveiscc
for %%P in (
    "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    "C:\Program Files\Inno Setup 6\ISCC.exe"
) do if exist %%P if not defined ISCC set "ISCC=%%~P"
if "%ISCC%"=="" (
    echo *** 没找到 Inno Setup 6 的 ISCC.exe ***
    echo     请先安装：winget install JRSoftware.InnoSetup
    echo     或设置：set ISCC="路径\ISCC.exe"
    goto :err
)
:haveiscc
echo Using ISCC: %ISCC%

REM ---- 3) 编译安装包 ----
echo.
echo [installer] compiling...
"%ISCC%" "installer\pureflac.iss"
if errorlevel 1 goto :err

echo.
echo ============================================================
echo  Installer OK: dist\installer\
dir /b "dist\installer\*.exe"
echo ============================================================
exit /b 0

:err
echo.
echo *** BUILD FAILED ***
exit /b 1
