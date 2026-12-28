@echo off
REM Starts the EduMind backend and web app in two windows, then opens the browser.
REM To stop: close the two windows named "EduMind backend" and "EduMind web app".
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"

where python >nul 2>nul
if errorlevel 1 goto nopython
where npm >nul 2>nul
if errorlevel 1 goto nonode

curl.exe -s -f -o nul http://127.0.0.1:8000/system/llm
if not errorlevel 1 (
  echo The backend is already running. To load new code, close its window and run this file again.
) else (
  echo Starting the backend...
  start "EduMind backend" cmd /k python -m edumind.api
)
curl.exe -s -f -o nul http://localhost:5173
if not errorlevel 1 (
  echo The web app is already running.
) else (
  echo Starting the web app...
  start "EduMind web app" cmd /k "cd frontend && npm run dev"
)

echo Waiting for the backend. The first start can take a minute or two.
set /a tries=0
:wait
set /a tries+=1
curl.exe -s -f -o nul http://127.0.0.1:8000/system/llm
if not errorlevel 1 goto ready
if %tries% geq 90 goto slow
timeout /t 2 /nobreak >nul
goto wait

:ready
echo EduMind is ready: http://localhost:5173
start "" http://localhost:5173
timeout /t 5 >nul
exit /b 0

:slow
echo The backend did not answer. Read the message in the "EduMind backend" window and send it to Claude.
pause
exit /b 1

:nopython
echo Python was not found. Open Anaconda Prompt, go to this folder and run start_edumind.bat from there.
pause
exit /b 1

:nonode
echo Node.js was not found. Install it from https://nodejs.org and run this file again.
pause
exit /b 1
