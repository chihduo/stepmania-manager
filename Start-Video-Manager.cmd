@echo off
setlocal
pushd "%~dp0.."
wsl.exe --cd "%CD%" -- bash -lc "python3 VideoManager/launcher.py"
if errorlevel 1 pause
popd
