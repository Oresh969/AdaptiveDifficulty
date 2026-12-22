@echo off
setlocal
rem AdaptiveDifficulty inference service launcher (double-click or run from cmd).
rem Uses the project virtual environment directly; no manual activation needed.
cd /d "%~dp0"
set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo [ERROR] Project virtual environment not found: "%CD%\.venv\Scripts\python.exe"
    echo Create it and install dependencies from requirements.txt first.
    pause
    endlocal & exit /b 1
)
echo Starting AdaptiveDifficulty inference service...
echo Press Ctrl+C to stop the service.
"%PYTHON%" "ML\service\app.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] Service exited with code %EXIT_CODE%. See messages above.
    pause
)
endlocal & exit /b %EXIT_CODE%
