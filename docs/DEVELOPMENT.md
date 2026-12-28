# Разработка CSV Workbench

[README](../README.md) · [Руководство пользователя](USAGE.md) · [Roadmap](../ROADMAP.md)

## Окружение

Нужны Python 3.12+ и uv. Из корня проекта установите зависимости приложения, тестов и упаковки:

```sh
uv sync --locked --python 3.12 --extra desktop --extra dev --extra build
uv run --locked --extra desktop csv-workbench
```

Набор `desktop` устанавливает PySide6 для графического интерфейса; `dev` — pytest и Ruff; `build` — PyInstaller. Общий движок использует DuckDB, Polars и charset-normalizer. На macOS версии PySide6-Essentials и shiboken6 закреплены совместно в `pyproject.toml` и `uv.lock`.

На Ubuntu 24.04 CI устанавливает системные библиотеки Qt следующими командами:

```sh
sudo apt-get update
sudo apt-get install -y libegl1 libxcb-cursor0 libxkbcommon-x11-0
```

## Устройство проекта

| Область | Основные файлы |
| --- | --- |
| Запуск и диагностика | [`main.py`](../src/csv_workbench/main.py), [`app_diagnostics.py`](../src/csv_workbench/app_diagnostics.py) |
| Окно, таблица и фоновые операции | [`ui.py`](../src/csv_workbench/ui.py), [`accessibility.py`](../src/csv_workbench/accessibility.py) |
| Формат CSV, выборки и дисковые результаты | [`core.py`](../src/csv_workbench/core.py), [`wide.py`](../src/csv_workbench/wide.py), [`csv_cache.py`](../src/csv_workbench/csv_cache.py) |
| Правки, история и восстановление | [`edits.py`](../src/csv_workbench/edits.py), [`recovery.py`](../src/csv_workbench/recovery.py), [`reload.py`](../src/csv_workbench/reload.py) |
| SQL | [`sql_source.py`](../src/csv_workbench/sql_source.py), [`sql_results.py`](../src/csv_workbench/sql_results.py), [`sql_sort.py`](../src/csv_workbench/sql_sort.py), [`sql_completion.py`](../src/csv_workbench/sql_completion.py) |
| Сессии и настройки | [`session.py`](../src/csv_workbench/session.py), [`presets.py`](../src/csv_workbench/presets.py), [`recent.py`](../src/csv_workbench/recent.py) |

Таблица читает ограниченное окно данных. Фильтры, сортировка, unique, поиск и экспорт обрабатывают всю текущую выборку. Тяжёлые задачи выполняются в фоне; их отмена и устаревшие результаты проверяются отдельно. Правки и история хранятся на временном диске. Save сохраняет весь документ, экспорт — выбранное представление.

## Тесты и проверки

```sh
uv run --locked --extra desktop --extra dev --extra build pytest
uv run --locked --extra desktop --extra dev --extra build ruff check src tests scripts
uv lock --check
```

Если меняются спецификации, выполните установленным OpenSpec CLI:

```sh
openspec validate --all --strict
```

Быстрый smoke запускает реальный путь открытия и экспорта на контрольных данных:

```sh
uv run --locked --extra desktop csv-workbench --smoke-test
```

На macOS отдельно доступна нативная проверка Cocoa/Accessibility:

```sh
uv run --locked --extra desktop csv-workbench --accessibility-smoke-test
```

Нативный тест открывает окно и проверяет настоящий редактор, фокус, обход Accessibility, активную отмену и очистку таблиц. Окно должно сохранять активность во время проверки: потеря фокуса может закрыть редактор и завершить тест ошибкой. Такой результат фиксируется как ошибка проверки; успешные unit-тесты его не заменяют. Полный ручной сценарий VoiceOver учитывается отдельно.

## Автономная сборка

На целевой ОС и архитектуре:

```sh
uv run --locked --extra desktop --extra build python scripts/build_desktop.py
```

Скрипт собирает приложение, проверяет его запуск и создаёт архив в `dist/`. На macOS дополнительно проверяются версия bundle, подпись и нативный frozen Cocoa smoke. Ошибка обязательной проверки останавливает упаковку.

| Платформа | Исполняемый файл |
| --- | --- |
| Windows | `dist/csv-workbench/csv-workbench.exe` |
| Linux | `dist/csv-workbench/csv-workbench` |
| macOS | `dist/csv-workbench.app/Contents/MacOS/csv-workbench` |

[`Desktop builds`](../.github/workflows/desktop.yml) выполняет весь pytest и сборку отдельно на Windows x64, Linux x64, macOS Intel и Apple Silicon. Linux-задание устанавливает нужные системные библиотеки Qt. Сборка одной архитектуры не подтверждает другую; результаты CI относятся к точному commit SHA. Текущий статус проверок хранится в [roadmap](../ROADMAP.md) и отчётах OpenSpec.

## Большие файлы и замеры

Методика, схемы входных данных, результаты и ограничения собраны в [BENCHMARK.md](../BENCHMARK.md). Для повторения используйте соответствующий скрипт и данные того же профиля, например:

```sh
uv run --locked --extra desktop python scripts/benchmark_csv.py path/to/small.csv path/to/large.csv
uv run --locked --extra desktop python scripts/benchmark_multitab.py wide-5000000.csv wide-20000000.csv
```

Скрипты с `resource` рассчитаны на macOS/Linux. Сверяйте схему CSV с разделом отчёта. Изменения обработки больших данных сопровождаются замерами времени, пика RSS и временного диска на 5 и 20 млн строк. Указывайте долю выбранных строк, ширину данных, число уникальных значений, версии движков и включён ли Qt в замер. Лимит памяти DuckDB не равен пределу RSS всего приложения.

## Изменения через OpenSpec

Для функционального этапа создаются proposal, design, tasks и дельты требований в `openspec/changes/`. Реализация сопровождается содержательными регрессионными тестами; результаты и ограничения записываются в отчёт, а статус — в roadmap. После выполнения этап архивируется с обновлением активных спецификаций.

Актуальные контракты: [CSV и таблица](../openspec/specs/csv-preview/spec.md), [поставка desktop-приложения](../openspec/specs/desktop-distribution/spec.md). Исторические планы и результаты находятся в `openspec/changes/archive/`; они описывают состояние соответствующих коммитов.

Изменения README и описаний пакета не требуют повторных замеров CSV. Перед публикацией новой версии проверяются точный релизный коммит, четыре автономных пакета и их контрольные суммы; инструкции и отчёты прежних релизов находятся в [`docs/releases/`](releases/).
