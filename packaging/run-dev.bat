@echo off
rem UNRUN: written for Windows 11. Install requirements.txt first (build.bat does).
setlocal
cd /d "%~dp0.."
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
set "PYTHONPATH=src"
python -m sryatool.app
