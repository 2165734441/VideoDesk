@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0.."
if exist ".local\mcp-port.txt" (
  set /p PORT=<".local\mcp-port.txt"
  powershell -NoProfile -Command "try{$r=Invoke-RestMethod http://127.0.0.1:!PORT!/healthz -TimeoutSec 1; if($r.ok){exit 0}}catch{}; exit 1"
  if not errorlevel 1 (
    echo MCP already running: http://127.0.0.1:!PORT!/mcp
    exit /b 0
  )
)
set "PY=%~dp0..\.local\mediacrawler-venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo Starting LumaDesk MCP on the first free port from 3939...
"%PY%" "%~dp0server.py" %*
