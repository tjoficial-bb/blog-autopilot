@echo off
REM Instalacao no Windows (rode uma vez, com duplo clique)
cd /d "%~dp0"
python --version || (echo Instale o Python 3.11+ em https://www.python.org/downloads/ marcando "Add to PATH" & pause & exit /b)
python -m venv .venv
call .venv\Scripts\activate.bat
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Pronto! Agora abra o arquivo .env e config\blogs.yaml e preencha as chaves.
echo Depois teste com:  .venv\Scripts\python run.py check
pause
