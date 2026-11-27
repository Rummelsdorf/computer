@echo off
setlocal
if exist .build rmdir /s /q .build
mkdir .build
copy /Y agent.py llm.py tools.py .build\ >nul
python -m zipapp .build -o termux-agent.pyz -m "agent:main"
rmdir /s /q .build
echo Fertig: termux-agent.pyz
