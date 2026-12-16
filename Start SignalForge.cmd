@echo off
cd /d "%~dp0"
if not exist "web\node_modules" (
  pushd web
  call npm install
  if errorlevel 1 exit /b 1
  popd
)
pushd web
call npm run build
if errorlevel 1 exit /b 1
popd
".venv\Scripts\python.exe" -B web_api.py --open
