@echo off
REM Положите ярлык на этот файл в папку автозагрузки Windows (Win+R -> shell:startup)
REM Предварительно установите пакеты: pip install pywin32 fastapi uvicorn pydantic
REM (python-multipart НЕ нужен — эндпоинты работают только с JSON)
REM И разрешите порт 8001 в брандмауэре Windows, чтобы хост мог достучаться извне:
REM netsh advfirewall firewall add rule name="Visio Bridge 8001" dir=in action=allow protocol=TCP localport=8001
REM Важно: порт 8001 выбран отдельно от Word-моста на 8000, чтобы не было конфликта.

cd /d "%~dp0"
python -m uvicorn vis_win_bridge:app --host 0.0.0.0 --port 8001
