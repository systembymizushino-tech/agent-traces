@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo Running the Gemini debugging agent on all 10 FixBench tasks (about 20-30 minutes)...
%PY% -u -m traces.agent --attempts 1 > agent_log.txt 2>&1
type agent_log.txt
pause
