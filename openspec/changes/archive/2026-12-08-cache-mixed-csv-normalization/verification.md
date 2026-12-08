# Проверка кеша нормализации — 2026-12-08

## Реализация

Bounded process-local cache: 4 ГиБ/8 mixed copies, ключ path/revision/CsvFormat, LRU с lease. Ошибка, отмена и clear во время build не публикуют результат; ожидание отменяется независимо, разные ключи строятся параллельно. Oversized и обычные CSV-копии освобождаются по завершении операции. Завершение процесса очищает retained cache. Новый нормализатор проверяет strict CSV/ширину без пересоздания каждого значения: переписывает только окончание записи и сохраняет исходные токены NULL/empty/Unicode/кавычек.

Независимый review обнаружил и помог воспроизвести warm-cache regression сравнения: кеш второго источника менял глобальный new_line для уже открытого первого CR/CRLF-файла. Исправление допускает ранний warm lookup только для первого зарегистрированного источника; дальнейшее переключение в canonical mode происходит прежним безопасным retry. Добавлены 12 регрессий CR/CRLF/LF × два порядка × разные форматы. Ранее открытая lease остаётся действительна до завершения чтения.

## Тесты

**85 новых unit tests:** 59 строгой нормализации и 26 кеша/интеграции. Проверены custom delimiter/quote, UTF-8 BOM/UTF-16/cp1251, tiny blocks, quoted CR/LF/CRLF, пустая запись и EOF, NULL/empty/Unicode, malformed grammar/width, 4097 столбцов, cancellation до/во время/после записи, LRU/budget/oversized, независимые waiters, failed builder/temp creation, generation clear, revision/format invalidation, compare с прогретым кешем. Существующий тест cleanup обновлён к новому владельцу scratch и отмене после завершённой нормализации.

Полный локальный прогон после больших замеров:

```sh
.venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py -o faulthandler_timeout=45
```

**1151 passed in 41.24s**. Единственный нативный Cocoa-тест исключён локально по ранее подтверждённому ограничению фокуса; он остаётся обязательным для обеих macOS CI, вместе с frozen smoke. Ruff src/tests/нового harness, строгий OpenSpec и git diff checks проходят.

## Ресурсы и границы

[5/20 млн строк, сырые данные и методика](benchmarks.md): первая страница 6,027 / 24,332 с против прежних 15,13 / 59,93 с; повторная 19/18 мс, count 0,258 / 0,955 с. Активная нормализация отменена за 0,400 / 0,409 мс, cleanup полный, SHA исходников прежний. Итоговый RSS worker по всем последовательным фазам 1688,7 / 2186,0 МиБ; это не лимит памяти. Пики временного диска 428,1 / 2705,8 МиБ включают retained copy. Высокая память distinct и другие native allocations остаются следующим этапом.

Ручная GUI/VoiceOver-приёмка не проводилась. Кеш живёт только в процессе, проверка источника основана на существующей stat-ревизии, а активные uncached copies могут увеличивать общий временный диск сверх retained cache budget.

## Публикация и CI

Коммит **`39679eb4c2cb8b4d59a38e7de690d69a1ba9d565`** отправлен в main. [CI 48081090417](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417) завершён **success** для этого точного head:

| Платформа | Pytest | Автономная сборка |
| --- | --- | --- |
| Linux x64 | 1151 passed, 1 Cocoa-only skipped; 78,36 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417/artifacts/16177192037) |
| Windows x64 | 1151 passed, 1 Cocoa-only skipped; 204,14 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417/artifacts/16176543453) |
| macOS Intel | 1152 passed; 392,36 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417/artifacts/16177918365) |
| macOS Apple Silicon | 1152 passed; 105,05 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417/artifacts/16177002421) |

Frozen smoke успешен на всех ОС, source Cocoa и обязательный frozen Cocoa — на обеих macOS. Нативный worker отменён (`busy_native_cancelled=true`), `table-cleanup-end` достигнут за 23,34 с Intel / 9,03 с ARM по внутренним фазам, без времени запуска процесса. Windows tests/build не выдали ошибок удаления временных файлов или unraisable cleanup. При проверке все четыре артефакта имели exact head и `expired=false`.

Этап закрыт после успешного CI; итоговый архив и обновление roadmap публикуются вместе со следующим этапом отдельным коммитом.
