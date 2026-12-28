@echo off
rem UNRUN: written for Windows 11. Needs Python 3.11+ and git on PATH.
setlocal
cd /d "%~dp0.."
if not exist .venv (py -3 -m venv .venv || goto :fail)
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
python -m pip install -r requirements.txt pyinstaller || goto :fail
pyinstaller --noconfirm --clean packaging\sryatool.spec || goto :fail
echo Built dist\SryaTool\SryaTool.exe
exit /b 0
:fail
echo BUILD FAILED
exit /b 1
