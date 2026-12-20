@echo off
rem oqa launcher for cmd and PowerShell. Finds a Python 3.10+ that really runs (skips the Microsoft Store stub).
setlocal
set "HERE=%~dp0..\"
set PYTHONUTF8=1
if defined OQA_PYTHON_EXE (
  set BOOT_PY="%OQA_PYTHON_EXE%"
  goto launch
)
for %%P in ("py -3" "python" "python3") do (
  %%~P -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && (
    set "BOOT_PY=%%~P"
    goto launch
  )
)
echo oqa: no working Python 3.10+ found. Install Python from python.org or the Microsoft Store.
echo Open a new terminal and rerun this launcher with doctor --fix.
exit /b 1

:launch
%BOOT_PY% "%HERE%bootstrap.py" %*
exit /b %ERRORLEVEL%
