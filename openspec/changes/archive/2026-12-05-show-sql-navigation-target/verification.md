# Проверка исправления, 2026-12-05

## Воспроизведение

Автономная ARM64-сборка `d958039` из [CI 47513134473](https://github.com/wa-pis/csv-workbench/actions/runs/47513134473), CSV с 5 000 000 строк / 532 833 450 байт. После Go to Row 5 000 000 SQL-таблица выбирала правильную ячейку, но показывала начало загруженной страницы. Поиск `find-target-last` из конца результата загружал первую страницу и сообщал Match found, сохраняя прокрутку около строки 177. Цель появлялась после дополнительной стрелки.

## Исправление

`QSignalBlocker` подавлял внутреннюю синхронизацию прокрутки Qt во время применения SQL-страницы. Он удалён; существующий `adjusting` продолжает защищать обработчик подгрузки. Регрессия проверяет `visualRect` целевой ячейки внутри viewport после перехода к последней строке и поиска с возвратом к первой. До изменения тест падал: y=4577 при высоте viewport 271 пиксель.

## Повтор через интерфейс

В локальной автономной ARM64-сборке `/private/tmp/csv-workbench-manual-d958039/fixed/csv-workbench.app` выполнен тот же запрос:

```sql
SELECT id, number, state, marker FROM csv_data ORDER BY id DESC
```

- Go to Row 5 000 000 сразу показывает выбранный `id=0000000001`, `number=0`, `state=NULL`, без дополнительной стрелки.
- Find `find-target-last` из последнего буфера сразу показывает выбранный marker первой строки, `id=0005000000`.
- Переход 600 → 601 → 600 стрелками сохраняет верный порядок: `0004999401` → `0004999400` → `0004999401`.

Нативные AX-наблюдения и скриншоты подтверждали видимую целевую ячейку. SHA-256 исполняемого файла: `5592d6fa4fed4b0a7310a87842e36f138114e3d7034fcc68c41bb5c80d44b064`. [Общий отчёт ручной проверки](../../../../docs/manual-checks/2026-12-05-arm64-workbench-features.md) отдельно описывает исходный CI-артефакт, исправленную локальную сборку и проверки остальных четырёх возможностей.

## Автоматические проверки

```text
.venv/bin/pytest -q tests/test_sql_results_ui.py tests/test_sql_results.py tests/test_selection_range.py tests/test_virtual_selection_ui.py
88 passed in 5.46s

.venv/bin/ruff check src/csv_workbench/sql_results_ui.py tests/test_sql_results_ui.py
All checks passed!

openspec validate --all --strict --no-interactive
2 passed, 0 failed

git diff --check
no errors
```

Новая матрица CI для исправления не запускалась. Проверка не утверждает отсутствие всех косметических проблем: узкий gutter SQL обрезает длинные номера строк; это наблюдение записано в общем отчёте.
