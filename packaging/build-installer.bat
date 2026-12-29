@echo off
rem UNRUN: written for Windows 11. Builds the app, then the one-click installer.
rem Needs Python 3.11+, git, and Inno Setup 6.5 or later (https://jrsoftware.org/isdl.php),
rem plus the files under vendor\ (see packaging\README-drivers.md).
rem If Inno Setup is somewhere else:  set "ISCC=D:\path\to\ISCC.exe"
setlocal
cd /d "%~dp0.."

rem Find the compiler first, so a missing Inno Setup fails before the long build.
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC for %%I in (ISCC.exe) do set "ISCC=%%~$PATH:I"
if not defined ISCC goto :noinno

call packaging\build.bat || goto :fail
"%ISCC%" packaging\installer.iss || goto :fail
echo.
echo Installer is in: %CD%\dist\installer\
dir /b dist\installer\Syriatool-Setup-*.exe
exit /b 0
:noinno
echo Inno Setup 6 was not found. Install 6.5 or later from https://jrsoftware.org/isdl.php
:fail
echo INSTALLER BUILD FAILED
exit /b 1
