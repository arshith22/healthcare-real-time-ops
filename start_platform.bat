@echo off
setlocal
cd /d "%~dp0"

where python3.15 >nul 2>nul
if %ERRORLEVEL%==0 (
    python3.15 app.py --open %*
    goto :eof
)

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 app.py --open %*
    goto :eof
)

python app.py --open %*
