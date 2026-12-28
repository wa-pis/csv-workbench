# Проверка defer-terminal-open-validation

**Этап отменён решением владельца:** TUI полностью удаляется в `remove-terminal-client`. Это архив незавершённой проверки, а не подтверждение полного CI.

## Причина и воспроизведение

Диалог запускал чтение через 250 мс после любых Changed, включая события первоначального заполнения и черновик пути. Headless воспроизведение: blank Ctrl+O нейтрален, но предзаполненный `FormatDialog` с несуществующим путём сам показывал Errno2 без ввода/команд после mount. Происхождение текста пути на пользовательском скриншоте из него установить нельзя; исправление устраняет саму преждевременную проверку.

До исправления новый тест незавершённого пути упал за 1.14 с: backend получил draft path без Preview/Enter/Open. После исправления: 267 terminal/entry/helper tests прошли за 54.07 с в Qt-free окружении. Добавлены 11 cases: mount blank/prefill, ввод без чтения, пустые Preview/Enter/Open, явная ошибка и очистка, поздние ответы, actual path до обработки Changed и устаревший debounce. Прежний TSV/NULL/empty сценарий теперь запрашивает Preview явно; автоматическая смена формата сохранена и проверена.

Snapshot полей заменяет временное подавление `_loading`, поэтому настоящий новый ввод не пропускается. Scope фонового запроса и таймер проверяют dialog identity, serial и actual fields; ни старый успех, ни ошибка не принимаются после нового ввода.

## Локальные проверки

- Полный терминальный набор: 267 passed, 54.07 с.
- До окончательного общего прогона связанный UI/edit/export набор: 88 passed, 42.33 с; затем точечные проверки новых queued-event/timer случаев.
- Ruff `check src tests scripts/check_terminal_install.py`, `git diff --check` и OpenSpec strict: passed.
- Собранный wheel установлен обычным resolver в новое окружение: 14 runtime-пакетов без Qt/pywinpty, headless CSV/TSV и настоящий POSIX PTY preview/Open/Ctrl+End/Ctrl+Home/Ctrl+Q passed. [Отчёт](local-install-report.json).

Последний wheel-прогон выполнен до дополнительного owner-guard таймера и удаления дублирующей остановки таймера; эти изменения покрыты окончательным общим unit-прогоном. CI повторно собирает wheel из точного отправленного коммита и проверяет его на четырёх платформах. Алгоритмы CSV и desktop не менялись, замеры 5/20 млн строк не повторялись.

## CI

Проверяется точный коммит `86e65c0cf4e44a5ad2c4c9aead766f5b39e88dca`.

Промежуточный результат на 2026-12-28 20:12 UTC:

| Платформа | [Terminal CI](https://github.com/wa-pis/csv-workbench/actions/runs/52373928526) | [Desktop CI](https://github.com/wa-pis/csv-workbench/actions/runs/52373928647) |
| --- | --- | --- |
| Linux x64 | success; 267 passed, 97.08 с | success; 1311 passed, 1 skipped, 119.92 с |
| Windows x64 | success; 265 passed, 2 POSIX skipped, 113.93 с | success; 1310 passed, 2 skipped, 199.23 с |
| macOS Intel | success; 267 passed, 279.62 с | queued, runner не назначен |
| macOS Apple Silicon | queued, runner не назначен | queued, runner не назначен |

Проверены отчёты установленных терминальных пакетов [Linux](https://github.com/wa-pis/csv-workbench/actions/runs/52373928526/artifacts/18082158303), [Windows](https://github.com/wa-pis/csv-workbench/actions/runs/52373928526/artifacts/18081678467) и [Intel Mac](https://github.com/wa-pis/csv-workbench/actions/runs/52373928526/artifacts/18084295226): по 14 runtime-пакетов без Qt/pywinpty, headless CSV/TSV passed, настоящий POSIX PTY либо Windows ConPTY с `stdin/stdout.isatty=true`, Open и навигация в начало/конец и выход passed.

Три оставшихся задания macOS стоят в очереди GitHub без runner и шагов. Полный CI пока не подтверждён: задача 2.4 и этап остаются открытыми. Новый публичный релиз и ручная проверка в пользовательском терминале не объявляются выполненными.

## Отмена направления

После нового запроса владельца удалить TUI повторные CI-запуски остановлены. Первичная попытка не получила macOS runners: GitHub сообщил `The job was not acquired by Runner of type hosted even after multiple attempts` и ограничения capacity. Полный CI этого исправления не подтверждён; задача 2.4 отменена вместе с терминальным клиентом. Дельта требований исправления не переносится в активную спецификацию.
