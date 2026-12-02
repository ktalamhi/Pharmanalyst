@echo off
REM Weekly collection + report. Schedule with Task Scheduler (see README).
cd /d "%~dp0.."
if not exist logs mkdir logs
call .venv\Scripts\activate.bat
python -m exam_demand all >> logs\run.log 2>&1
