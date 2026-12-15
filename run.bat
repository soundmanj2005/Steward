@echo off
REM Starts Steward on http://127.0.0.1:8000 (only reachable from this computer).
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\pip install -q -r requirements.txt
)
.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000
