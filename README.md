# visio-gost-mcp

MCP-сервер для построения блок-схем алгоритмов по **ГОСТ 19.701-90** (ИСО 5807-85)
в **Microsoft Visio** через COM-мост внутри Windows VM.

## Назначение

Сервер принимает семантическое описание блок-схемы (узлы, рёбра, направление,
формат страницы), выполняет детерминированную раскладку и отправляет
спецификацию в Windows VM, где Visio строит `.vsdx` и экспортирует `.pdf`.

## Архитектура

- **Linux-сторона** (`visio-gost-mcp`): хранит сессии, валидирует спецификацию,
  раскладывает узлы, общается с мостом по HTTP.
- **Windows VM** (`windows_vm_bridge/`): FastAPI + COM Microsoft Visio.
  Пишется отдельным агентом; этот каталог не трогается.

## Установка и запуск

```bash
pip install -e .
visio-gost-mcp --transport stdio
```

Для Claude Desktop / Cursor / Claude Code используется транспорт `stdio` (по умолчанию).

## Переменные окружения

| Переменная | Значение по умолчанию | Описание |
|------------|----------------------|----------|
| `VISIO_BRIDGE_URL` | `http://127.0.0.1:8001` | URL моста Visio в VM |
| `VISIO_BRIDGE_MODE` | `upload` | `upload` (base64) или `shared_path` (UNC) |
| `WINAPPS_LINUX_ROOT` | `$HOME` | Корень Linux для UNC-конверсии |
| `WINAPPS_WIN_ROOT` | `\\tsclient\home` | Корень Windows VM |

## Инструменты MCP

- `list_gost_symbols()` — таблица символов ГОСТ 19.701-90.
- `health_check()` — проверка связи с VM.
- `inspect_stencil()` — доступные Visio-master'ы в VM.
- `build_flowchart(...)` — построить диаграмму и экспортировать.
- `add_nodes`, `add_edges`, `update_node`, `update_edge`, `remove_node` — правки.
- `get_flowchart`, `rebuild` — просмотр и пересборка.
- `render_diagram_pages` — PNG-страницы PDF для визуальной проверки.

## Статус

Базовый пакет готов. **Nix-пакетизация — следующий шаг.**

См. также: `windows_vm_bridge/README_VM_INSTALL.md`.
