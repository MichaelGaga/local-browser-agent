@echo off
cd /d "%~dp0"
echo Building Local Browser Agent.exe - this takes about 5 minutes the first time.
where py >nul 2>nul || (echo Python isn't installed. Get it from python.org, tick "Add to PATH", then run this again. & pause & exit /b 1)
where git >nul 2>nul || (echo Git isn't installed. Get it from git-scm.com, then run this again. & pause & exit /b 1)
set PY=py -3
py -3.12 -c "" >nul 2>nul && set PY=py -3.12
if not exist .venv %PY% -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip >nul
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller || (echo Install failed. & pause & exit /b 1)
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
.venv\Scripts\pyinstaller --noconfirm --clean browser_agent.spec || (echo Build failed. & pause & exit /b 1)
"dist\Local Browser Agent\Local Browser Agent.exe" --selftest || (echo The built app failed its self-test. & pause & exit /b 1)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Local Browser Agent.lnk'); $s.TargetPath='%~dp0dist\Local Browser Agent\Local Browser Agent.exe'; $s.WorkingDirectory='%~dp0dist\Local Browser Agent'; $s.IconLocation='%~dp0dist\Local Browser Agent\Local Browser Agent.exe,0'; $s.Save()"
echo.
echo Done. "Local Browser Agent" is on your desktop.
start "" "dist\Local Browser Agent\Local Browser Agent.exe"
