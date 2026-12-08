# Проверка памяти unique — 2026-12-08

## Реализация

Точные частоты считаются восемью hash partitions; каждая group и final sort используют собственный DuckDB connection 128 МиБ/2 threads. Один narrow ingestion сохраняет эффективный столбец с фильтрами и правками. Обычный unique без правок использует тот же ingestion с пустым overlay; Polars остаётся для сортировки и wide staging. Wide distinct передаёт готовые узкие части общему helper. Hash выбирает только часть: GROUP BY по самому значению сохраняет точные Unicode/NULL/empty, коллизии не сливают значения, singletons остаётся точным.

Готовый Parquet уже отсортирован; facet pages/search используют single-file scan с preserve_insertion_order=True, без повторного ORDER BY Value. Projection/WHERE/LIMIT/OFFSET сохраняют порядок. Optimizer может сортировать только ограниченную страницу по file index/row number после streaming limit; это не прежняя сортировка миллионов Value. [Правило DuckDB](https://duckdb.org/docs/sql/dialect/order_preservation).

## Юнит-тесты и review

Добавлены **45 тестов**: 25 общего helper/интеграции/native plain и 20 paging. Проверены несколько входных Parquet, exact Unicode/NULL/empty/SQL-подобные значения и имена, zero rows/singletons, narrow/plain/editable/wide, AND/OR/value groups, правки/добавления/удаления, четыре формата с encoding/quote/header, один native CSV COPY, isolated budgets, ошибки и отмена первой/последней group/final sort/ingestion, старый output и cleanup при удержанном traceback. Физический порядок проверен полностью на 32 785 вариантах / 17 row groups, с search/Unicode/NULL last, offset 2**40, лимитами 1/37/200 и ограничением fetch до limit+1.

Независимый read-only review не нашёл конкретных дефектов hash semantics, overlay/filters, cancel.publish и закрытия native handles. Полный первый прогон после нового native plain dispatch выявил устаревший тест: он отменял итератор Polars, который unique больше не вызывает. Сценарий перенесён на общую границу native preparation; wide cancellation после двух строк сохранена. Активный native COPY отдельно подтверждён большими замерами. Исправленный targeted прогон — 46 passed / 2,60 с.

Итоговый полный локальный прогон: **1196 passed in 48.20s** (`.venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py -o faulthandler_timeout=45`). Ruff src/tests/обоих harness, строгий OpenSpec и git diff checks проходят. Нативный Cocoa-тест сохраняется обязательным в CI обеих macOS; локальный основной suite запускается без него из-за ранее подтверждённого ограничения фокуса среды.

## Ресурсы и границы

[Финальные 14 сценариев](benchmarks.md) выполнены последовательно на одинаковых fingerprints исходников. На 20 млн строк / 10 млн вариантов editable facet — **8,287 с / 427,4 МиБ RSS / 429,87 МиБ TMP**, обычный unique через публичный prepare_result — **8,355 с / 457,7 МиБ / 421,93 МиБ**. Базовый editable facet был 6,976 с / 1159,1 МиБ / 251,20 МиБ. Снижение памяти оплачивается дополнительными чтениями и диском. Последняя страница — около 19 мс вместо 514 мс; полные counts/frequencies и границы страниц сверены.

Все шесть native cancellations наблюдались при живом COPY/connection не менее 5 мс: ingestion/group/sort остановлены за 1,67–2,99 мс, частичные файлы удалены. Все 14 worker проверили неизменную stat-ревизию источников и пустой TMPDIR после cleanup; полный SHA этим прогоном не вычислялся. RSS измерен отдельно от бюджета движка. Это один narrow backend workload на macOS, без статистических повторов, тысяч столбцов, других ОС и новой ручной GUI-приёмки. Windows native-handle cleanup и автономные сборки проверяются следующим CI точного опубликованного коммита.

## Первый CI и исправление фикстуры

Реализация отправлена как `fe454880b8ce507b5f2cc0e8785c5598127027eb`, [CI 48085765703](https://github.com/wa-pis/csv-workbench/actions/runs/48085765703). Windows завершил pytest с 8 failed / 1188 passed / 1 skipped: новая Unicode-фикстура открывала CSV без явной кодировки и падала на греческом тексте в cp1252 до вызова backend. Исправлена запись фикстуры с `encoding='utf-8'`; assertions и runtime не менялись. Повторный локальный suite на стабильном Qt 6.12.1 — **1196 passed in 43.72s**. Этап остаётся открытым до успешного повторного CI всех четырёх платформ; первый Windows run не считается пройденным.
