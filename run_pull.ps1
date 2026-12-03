# Thin wrapper for Task Scheduler. Edit the state list in run_all.py (STATES).
Set-Location $PSScriptRoot
python run_all.py
exit $LASTEXITCODE
