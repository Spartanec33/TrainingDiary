@echo off
cd /d "%~dp0"
docker compose up --build -d
if errorlevel 1 (
  echo Failed to start. Make sure Docker Desktop is running.
  pause
  exit /b 1
)
start "" http://localhost:18080
 echo Open http://localhost:18081/docs for reports API.
pause
