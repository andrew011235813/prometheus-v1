@echo off
cd /d "C:\Users\User\Desktop\Prometheus"
call "C:\Users\User\Desktop\Prometheus\venv\Scripts\activate.bat"
"C:\Users\User\Desktop\Prometheus\venv\Scripts\pythonw.exe" "C:\Users\User\Desktop\Prometheus\main.py" >> "C:\Users\User\Desktop\Prometheus\logs\autostart.log" 2>&1
