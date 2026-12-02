@echo off
REM Cria a tarefa diaria no Agendador do Windows (todo dia as 07:40).
REM O computador precisa estar ligado nesse horario.
cd /d "%~dp0"
schtasks /Create /SC DAILY /ST 07:40 /TN "BlogAutopilot" /TR "\"%~dp0rodar_diario.bat\"" /F
echo Tarefa "BlogAutopilot" criada. Para remover: schtasks /Delete /TN BlogAutopilot /F
pause
