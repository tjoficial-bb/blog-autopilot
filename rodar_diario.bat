@echo off
REM Roda 1 artigo por blog. Usado pelo Agendador de Tarefas do Windows.
cd /d "%~dp0"
if not exist logs mkdir logs
call .venv\Scripts\activate.bat
python run.py diario >> logs\diario.log 2>&1
