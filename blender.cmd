@echo off
rem Finds Blender 5.2 or newer. Set BLENDER_EXE to choose a specific one.
setlocal
set "EXE=%BLENDER_EXE%"
if not defined EXE for /D %%D in ("%ProgramFiles%\Blender Foundation\Blender 5.*") do if exist "%%~D\blender.exe" set "EXE=%%~D\blender.exe"
if not defined EXE for /f "delims=" %%B in ('where blender.exe 2^>nul') do if not defined EXE set "EXE=%%B"
if not exist "%EXE%" (
  echo Blender 5.2 was not found. Install it, or set BLENDER_EXE to blender.exe.
  pause
  exit /b 1
)
start "" "%EXE%" --python "%~dp0launch.py" %*
