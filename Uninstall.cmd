@echo off
setlocal
set "FCPY="
for /f "delims=" %%D in ('dir /b /ad /o-n "%ProgramFiles%\FreeCAD *" 2^>nul') do if not defined FCPY if exist "%ProgramFiles%\%%D\bin\python.exe" set "FCPY=%ProgramFiles%\%%D\bin\python.exe"
if not defined FCPY (
  echo FreeCAD Python not found.
  pause
  exit /b 2
)
"%FCPY%" -I -B "%~dp0setup.py" uninstall
set "rc=%ERRORLEVEL%"
if not "%~1"=="--quiet" pause
exit /b %rc%
