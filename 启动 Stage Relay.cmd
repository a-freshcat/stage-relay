@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"

echo.
echo ============================================================
echo   Stage Relay
echo ============================================================
echo.

if not exist "app.py" goto no_code
if not exist "relay\__init__.py" goto no_code

where python >nul 2>nul
if errorlevel 1 goto no_python

python -m relay.version
if errorlevel 1 goto bad_version

echo.
python app.py --open %*
set "RC=%ERRORLEVEL%"
if "%RC%"=="3" goto handover
if "%RC%"=="0" goto done
goto failed

:handover
python -m relay.switch --port 4318
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto failed
goto done

:no_code
python -m relay.messages no_code
goto stop_1

:no_python
python -m relay.messages no_python
goto stop_1

:bad_version
python -m relay.messages bad_version
goto stop_1

:failed
python -m relay.messages failed "%RC%"

:stop_1
pause
endlocal & exit /b 1

:done
endlocal & exit /b 0
