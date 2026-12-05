@echo off
REM Re-enqueue/fail papers stuck in queued/processing. Schedule every 5 min
REM with Windows Task Scheduler (or just run it before a demo).
call venv\Scripts\activate.bat
python manage.py sweep_stuck_papers
