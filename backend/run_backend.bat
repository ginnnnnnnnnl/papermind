@echo off
REM Quick start on Windows WITHOUT Postgres/Redis: SQLite + tasks run inline.
REM For the real stack see README.md ("Full stack").
call venv\Scripts\activate.bat
set CELERY_TASK_ALWAYS_EAGER=True
python manage.py runserver
