@echo off
setlocal
title Impostor Protocol
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 goto need_uv
goto run

:need_uv
echo.
echo Impostor Protocol needs a free helper program called "uv" to run.
echo uv sets up Python and everything else the game needs. It is not installed yet.
echo.
choice /c YN /n /m "Install uv now? (Y/N) "
if errorlevel 2 goto no_uv
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 goto install_failed
goto run

:no_uv
echo.
echo No problem. You can install uv yourself from this page:
echo https://docs.astral.sh/uv/
echo Then double-click this file again.
echo.
pause
exit /b 1

:install_failed
echo.
echo uv could not be installed. Check your internet connection and try again,
echo or install it yourself from https://docs.astral.sh/uv/
echo.
pause
exit /b 1

:run
echo Starting Impostor Protocol. Your browser will open in a moment...
uv run tip app
if errorlevel 1 (
    echo.
    echo Impostor Protocol stopped because of a problem. The message above says what went wrong.
    echo.
    pause
    exit /b 1
)
exit /b 0
