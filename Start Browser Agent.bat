@echo off
cd /d "%~dp0"
if not exist .venv (
  echo First run: installing, this takes a few minutes...
  set PY=py -3
  py -3.12 -c "" >nul 2>nul && set PY=py -3.12
  call %%PY%% -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw run.py %*
