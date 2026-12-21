@echo off
rem oqa launcher for cmd and PowerShell. Finds a Python 3.10+ that really runs (skips the Microsoft Store stub).
setlocal
set "HERE=%~dp0..\"
set PYTHONUTF8=1
for %%P in ("py -3" "python" "python3") do (
  %%~P -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && (
    %%~P "%HERE%bootstrap.py" %*
    exit /b %ERRORLEVEL%
  )
)
echo oqa: no working Python 3.10+ found. Install Python from python.org, then open a new terminal.
exit /b 1
