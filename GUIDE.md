# Краткое руководство: visio-gost-mcp

Плагин для построения блок-схем алгоритмов по **ГОСТ 19.701-90 (ЕСПД / ИСО 5807-85)** в Microsoft Visio 2024, работающем в Windows VM (winapps). Архитектура — как у docx-gost: Linux MCP-сервер + HTTP-мост с COM-автоматизацией внутри VM.

## Состав

| Часть | Где | Что делает |
|---|---|---|
| MCP-сервер | `~/visio-gost-mcp/src/` (бинарь `/etc/profiles/per-user/uki/bin/visio-gost-mcp`) | Модель схемы, раскладка, сессии, рендер PDF→PNG |
| COM-мост | `~/visio-gost-mcp/windows_vm_bridge/` (запущен в VM, порт **8001**) | Строит схему через Visio COM, отдаёт .vsdx + .pdf |
| Регистрация | `~/.config/opencode/opencode.json` → сервер `visio-gost` | Доступен агенту opencode |

## Быстрый старт (в сессии opencode)

1. `health_check` — убедиться, что мост в VM отвечает.
2. `list_gost_symbols` — какие символы ГОСТ доступны и их размеры.
3. `build_flowchart` — задать узлы и рёбра, получить `.vsdx` + `.pdf`:

```
nodes = [
  {id: "n1", kind: "terminator", text: "Начало"},
  {id: "n2", kind: "preparation", text: "i = 1, n = 10"},
  {id: "n3", kind: "process",     text: "Обработка элемента i"},
  {id: "n4", kind: "decision",    text: "i ≤ n?"}
  ...
]
edges = [
  {source: "n1", target: "n2"},
  {source: "n4", target: "n3", label: "да"},   # петля цикла
  {source: "n4", target: "n6", label: "нет"}
]
```

4. `render_diagram_pages` — увидеть PNG-рендер для проверки глазами.
5. Правки: `add_nodes` / `add_edges` / `update_node` / `update_edge` / `remove_node` → `rebuild`.

**Виды узлов (kind):** `terminator`, `process`, `decision`, `data`, `predefined_process`, `document`, `preparation`, `manual_input`, `manual_operation`, `display`, `onpage_connector`, `comment`.

**Опции build_flowchart:** `module_mm` (модуль `a`, по умолч. 15), `direction` = `tb`/`lr`, `page_format` = `a4`/`a3`, `orientation`, `font_size_pt`. Ручное позиционирование — поля `x_mm`/`y_mm`/`rank` у узла.

### Ручная трассировка рёбер (`path`, `label_at`, `arrow`)

Автотрассировка соединяет центры фигур прямыми коннекторами, а подпись Visio
кладёт на ось линии с прозрачным фоном — «да»/«нет» перечёркиваются, длинные
рёбра режут блоки. Для аккуратной схемы маршрут задаётся явно, в мм от левого
верхнего угла листа (та же система, что и `x_mm`/`y_mm` узлов):

```jsonc
{"source": "d1", "target": "p1", "label": "да",
 "path": [[82.5, 85.5], [38.0, 85.5], [38.0, 99.0]],
 "label_at": [55.0, 85.5],     // центр белой плашки подписи
 "arrow": true}                // false — для слияний, чтобы не было веера стрелок
```

Мост рисует отрезки по точкам (последний несёт стрелку) и ставит подпись на
непрозрачной плашке — линия под текстом рвётся, как в ГОСТ. Если `path` не
задан, ребро рисуется обычным коннектором с белой подложкой (`TextBkgnd`).

Гарнитура задаётся полем `font_name` спецификации (по умолчанию Times New Roman).

## Обслуживание VM-моста

- Запуск: в VM — `start_visio_bridge.bat` (ярлык в `shell:startup` для автозапуска).
- Проверка внутри VM: `http://127.0.0.1:8001/health`; с хоста: `curl http://127.0.0.1:8001/health`.
- Диагностика экспорта: `curl http://127.0.0.1:8001/export_probe`.
- Полная инструкция: `windows_vm_bridge/README_VM_INSTALL.md`.

## Пересборка после правок исходников

```bash
pkexec nix flake lock --update-input visio-gost-mcp   # ОБЯЗАТЕЛЬНО: иначе соберётся старая копия из lock
pkexec nixos-rebuild switch --flake /etc/nixos#nixos
```

Тесты: `nix-shell -p 'python3.withPackages (ps: with ps; [ pytest fastapi httpx pydantic pymupdf ])' --run 'cd ~/visio-gost-mcp && PYTHONPATH=$PWD/src python -m pytest tests/ -q'`

## ⚠️ Чего не делать

1. **Не переносить (move) `windows_vm_bridge/` в VM** — только копировать. Исходники должны оставаться в репозитории (дважды приходилось восстанавливать).
2. **Не забывать `nix flake lock --update-input`** — path-input запинен по narHash, пересборка без обновления lock молча собирает устаревшие исходники.

## Технические заметки

- Порт моста — **8001** (8000 занят Word-мостом docx-gost). Проброс в `~/.config/winapps/compose.yaml` (`USER_PORTS="8000,8001"`).
- Фигуры берутся из встроенного стенсила Visio «Basic Flowchart Shapes» (русская локализация: «Начало/окончание», «Процесс», «Решение», «Подпроцесс», «Документ», «Данные») и нормализуются под ГОСТ (модуль `a`, `b = 1.5a…2a`). Недостающие символы (шестиугольник «Подготовка», «Дисплей», «Ручной ввод/операция», «Комментарий») рисуются программно.
- PDF экспортируется каскадом: `ExportAsFixedFormat` (visPrintAll = **0**, не 1!) → `SaveAs .pdf` → `page.Export`, с проверкой факта появления файла.
- Ранжирование: longest-path по слоям с DFS-выделением обратных рёбер (петли не роняют раскладку), внутри слоя — barycenter; слои центрированы на листе.

## Дальше по плану

Тем же шаблоном (FastMCP на Linux + FastAPI/pywin32-мост в VM): **T-FLEX 17** (3D-модели, самый сложный) и **Mathcad 14** (Automation API сильно ограничен).
