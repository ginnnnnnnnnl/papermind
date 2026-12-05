@echo off
REM Celery worker on Windows. --pool=solo is required: Celery's default
REM prefork pool does not work on Windows.
call venv\Scripts\activate.bat
celery -A papermind worker --loglevel=info --pool=solo
