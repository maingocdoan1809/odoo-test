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
echo oqa: no working Python 3.10+ found. Install Python from python.org or the Microsoft Store, or install uv:
echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 ^| iex"  then:  uv python install 3.12
exit /b 1
