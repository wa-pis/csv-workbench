# Гонка отмены DuckDB — 2026-12-06

## Воспроизведение

[CI `7f18d59`](https://github.com/wa-pis/csv-workbench/actions/runs/47628848727), ARM job `146016448706`: `test_running_completion_interrupts_query` завершился `TimeoutError` в `future.result(timeout=5)`, остальные 792 теста прошли, включая native Cocoa. Pytest занял 299,40 с: выход ThreadPoolExecutor дождался непрерванного worker. Build/frozen ARM не запускался. Linux/Windows/Intel прошли тесты и frozen smoke. [Следующий `cce885d`](https://github.com/wa-pis/csv-workbench/actions/runs/47628928515) прошёл четыре платформы, но не исключил гонку.

Независимый разбор исходников DuckDB 1.5.6 подтвердил, что начало запроса сбрасывает idle interrupt. Поэтому существующий check непосредственно перед execute недостаточен. Управляемый fake останавливает execute после последнего check, игнорирует idle interrupts и требует interrupt после старта. До изменения production-кода тест детерминированно падал за **1,09 с**, не запуская огромный COPY.

## Исправление и регрессии

Один notifier создаётся только при отмене активного connection-контекста. Он повторяет interrupt через Event.wait(0.01). Cleanup снимает active и сигнализирует Event под прежним lock; join выполняется вне lock и до native close. Повторные cancel не создают дубликаты; UI не выполняет join. Атомарный publish сохраняет прежний lock/check/replace.

После изменения completion+cancellation: **11 passed in 0.43s**. Новый тест проверяет потерянную раннюю отмену, три cancel с одним notifier, завершение потока и отсутствие interrupt после close. Исходный `test_running_completion_interrupts_query` и timeout=5 не изменялись; он прошёл **10/10** отдельных повторов. Независимый review замечаний не выявил.

Итоговый локальный набор без Cocoa-теста: **795 passed in 37.68s**. Нативный тест остаётся обязательным в CI обеих macOS: в локальном запуске предыдущей версии тесту не удалось получить экран/активное окно. Ruff всего проекта, `git diff --check` и строгая проверка OpenSpec прошли. Результаты CI приведены ниже. Штатные операции не создают notifier, поэтому повторные замеры CSV на 5/20 млн строк не выполнялись. При первоначальном закрытии 2026-12-06 новая ручная GUI-приёмка не выполнялась; последующая проверка активной отмены приведена ниже.

## CI и закрытие

Коммит `e0a6064752a75a73b7d254abcf2cb49c51612a5d` отправлен в main. [CI 47629901797](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797) прошёл все четыре платформы без повторного запуска:

| Платформа | Pytest | Артефакт |
| --- | --- | --- |
| macOS Apple Silicon | 796 passed / 108,12 с | [15979845057](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797/artifacts/15979845057) |
| macOS Intel | 796 passed / 250,50 с | [15979293385](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797/artifacts/15979293385) |
| Windows | 795 passed, 1 skipped / 154,63 с | [15979357832](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797/artifacts/15979357832) |
| Linux | 795 passed, 1 skipped / 60,99 с | [15979506268](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797/artifacts/15979506268) |

На каждой платформе прошли все 9 completion cases, включая прежний running test и новый управляемый ранний cancel, а также оба cancellation tests. Frozen smoke прошёл везде. Source и frozen native Cocoa прошли на обеих macOS; frozen `table-cleanup-end` — ARM 9,15 с / Intel 13,41 с по внутренним фазам, без холодного запуска процесса. Артефакты соответствуют точному head, `expired=false` на дату проверки. Этап закрыт.

## Ручная приёмка Apple Silicon — 2026-12-07

В [CI-сборке `3a07bb1`](../../../../docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#отмена-автодополнения-на-большом-csv--пройдено) Cancel нажат при статусе Completing values на CSV с 5 млн строк. Независимый журнал зафиксировал рост `values.parquet` и удаление частичного файла после Cancel; первая попытка, завершившаяся до нажатия, не засчитана. Повторный запрос автодополнения дал одну подсказку, после него работают Go to Row и Down; происхождение подсказки отдельно не проверялось. Ручная проверка подтверждает активную отмену; попадание в точное окно гонки старта DuckDB подтверждается детерминированной регрессией, а не этим GUI-прогоном.

[Повтор в новой CI-сборке `539271b`](../../../../docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-539271b) прошёл 2026-12-07 с первой попытки: Cancel при Completing values, удаление растущего частичного Parquet, завершение нового запроса автодополнения и навигация Down подтверждены. Это активная отмена на 5 млн строк, без утверждения о попадании в точное окно гонки.

[Повтор в CI-сборке `d170de8`](../../../../docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-d170de8) прошёл 2026-12-08 с первой попытки на 5 млн строк: Cancel нажат при Completing values, журнал подтвердил рост и удаление частичного Parquet. Повторный запрос завершился, Go to Row и Down работают. Точное окно гонки этим GUI-прогоном не устанавливалось.
