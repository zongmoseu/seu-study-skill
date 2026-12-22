@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONHOME="
set "PYTHONPATH="
if exist ".sample-venv\Scripts\python.exe" (
  ".sample-venv\Scripts\python.exe" -c "import sys;sys.exit(sys.version_info[:2] not in [(3,11),(3,12)] or sys.maxsize < 2**32)" >nul 2>&1
  if not errorlevel 1 (
    ".sample-venv\Scripts\python.exe" start.py %*
    goto done
  )
)
for %%V in (3.12 3.11) do (
  py -%%V -c "import sys;sys.exit(sys.maxsize < 2**32)" >nul 2>&1
  if not errorlevel 1 (
    py -%%V start.py %*
    goto done
  )
)
for %%V in (312 311) do (
  for %%P in ("%LocalAppData%\Programs\Python\Python%%V" "%ProgramFiles%\Python%%V") do (
    if exist "%%~P\python.exe" (
      "%%~P\python.exe" start.py %*
      goto done
    )
  )
)
python -c "import sys;sys.exit(sys.version_info[:2] not in [(3,11),(3,12)])" >nul 2>&1
if errorlevel 1 (
  echo Please install 64-bit Python 3.12, then run start.cmd again.
  echo winget install -e --id Python.Python.3.12 --scope user
  set "rc=1"
  goto finish
)
python start.py %*
:done
set "rc=%errorlevel%"
:finish
popd
if "%~1"=="" pause
exit /b %rc%
