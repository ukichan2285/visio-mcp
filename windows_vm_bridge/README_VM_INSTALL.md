# Visio GOST MCP — мост внутри Windows VM

Этот каталог (`windows_vm_bridge/`) предназначен для запуска **внутри Windows VM**,
которую использует `winapps`. На VM должен быть установлен **Microsoft Visio 2024**
(или другая поддерживаемая версия с COM-интерфейсом).

## Что делает мост

FastAPI-приложение `vis_win_bridge.py` слушает порт **8001** и по HTTP
принимает уже рассчитанную спецификацию блок-схемы по ГОСТ 19.701-90.
Все координаты приходят в дюймах (внутренние единицы Visio).
Мост строит схему через COM (`pywin32`) и возвращает `.vsdx` + `.pdf`
либо сохраняет их по указанным Windows-путям (например, `\\tsclient\home\...`).

## Установка внутри Windows VM

### 1. Python

Если Python ещё не установлен, скачайте его с https://python.org (рекомендуется 3.11+).
**Важно:** при установке включите опцию «Add Python to PATH».

Проверьте в PowerShell или `cmd`:

```cmd
python --version
```

### 2. Зависимости

Внутри VM откройте каталог `windows_vm_bridge/` и установите пакеты:

```cmd
cd /d "C:\Users\<username>\visio-gost-mcp\windows_vm_bridge"
pip install pywin32 fastapi uvicorn pydantic
```

`python-multipart` **не нужен** — эндпоинты работают только с JSON.

### 3. Копирование файлов в VM

Вариант A — через RDP-шару `\\tsclient\home`:

1. На хосте положите каталог `windows_vm_bridge/` внутрь `~/visio-gost-mcp/`.
2. В VM откройте проводник и перейдите по адресу `\\tsclient\home\visio-gost-mcp\windows_vm_bridge`.
3. Скопируйте файлы на локальный диск VM (например, `C:\visio-gost-mcp\windows_vm_bridge`).

Вариант B — drag & drop через окно `winapps`.

### 4. Проброс порта 8001 на хосте

В `~/.config/winapps/compose.yaml` (или в вашем compose-файле winapps) добавьте
строку порта рядом с уже имеющимся пробросом Word-моста (8000):

```yaml
ports:
  - "8000:8000"   # Word bridge
  - "8001:8001"   # Visio bridge
```

Затем пересоздайте контейнер/VM winapps обычным способом.

### 5. Разрешение порта в брандмауэре Windows

Внутри VM выполните от имени администратора:

```cmd
netsh advfirewall firewall add rule name="Visio Bridge 8001" dir=in action=allow protocol=TCP localport=8001
```

### 6. Автозапуск

1. Нажмите `Win + R`, введите `shell:startup`, нажмите Enter.
2. Создайте ярлык на файл `start_visio_bridge.bat` из каталога моста.
3. При следующем входе в Windows мост запустится автоматически.

## Проверка

Внутри VM откройте браузер или PowerShell:

```cmd
curl http://127.0.0.1:8001/health
```

Ожидаемый ответ:

```json
{
  "status": "ok",
  "pywin32_available": true,
  "visio_available": true
}
```

С хоста (если порт проброшен):

```bash
curl http://127.0.0.1:8001/health
```

## Эндпоинты

- `GET  /health` — доступность pywin32 и Visio.
- `GET  /list_masters` — список мастеров из стенсила «Basic Flowchart Shapes».
- `POST /build_and_export` — JSON-спецификация → `{status, vsdx_b64, pdf_b64, warnings}`.
- `POST /build_and_export_path` — построение по Windows-путям.

## Диагностика частых ошибок

### `visio_available: false`

- Visio не активирован / не установлен.
- Попытка запуска COM из-под службы (service session). **Visio требует интерактивной сессии пользователя.**
  Запускайте мост только внутри залогиненного RDP/локального сеанса, а не через планировщик задач с флагом «Run whether user is logged on or not».

### Не найдены мастера стенсила

- При русской локализации Visio имена мастеров могут отличаться (`Начало/окончание`, `Процесс`, `Решение` и т.д.).
  Мост пробует несколько локализованных имён; если ни одно не подошло, фигура рисуется программно, а предупреждение попадает в `warnings`.

### `CoInitialize has not been called`

- Означает, что в коде забыли `pythoncom.CoInitialize()`. В этом мосте `CoInitialize()` вызывается внутри `threading.Lock` перед каждой COM-операцией.

### Порт недоступен с хоста

- Проверьте проброс в `compose.yaml`.
- Проверьте правило брандмауэра Windows.
- Убедитесь, что внутри VM мост слушает `0.0.0.0:8001`, а не `127.0.0.1:8001`.
