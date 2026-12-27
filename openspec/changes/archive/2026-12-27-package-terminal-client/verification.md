# Проверка package-terminal-client

**Этап закрыт 2026-12-27.** Терминальная установка и запуск, а также автономные desktop-сборки прошли CI всех четырёх платформ для точного `4fe8b3372b2b0a370b65bda1dfcd2a2b9cfbe43f`. Ниже отдельно сохранены метод, локальные результаты и найденная в первом CI гонка с её исправлением.

## Метод

Изменение разделяет зависимости общего движка, TUI и desktop. Новых алгоритмов обработки CSV нет; повторные замеры 5/20 млн строк для пакетирования не выполнялись. Предыдущие [замеры TUI](../2026-12-27-open-csv-in-terminal/benchmarks.md) сохраняют свои ограничения.

Проверка установки собирает wheel и обычным resolver устанавливает `[tui]` в новый venv без системных site-packages. `--no-deps` не используется. Helper и целевой Python — разные окружения; Windows-only pywinpty остаётся в helper. Целевой процесс запускается с `-I`, из временной папки вне checkout, без PYTHONPATH. Проверяются installed metadata, отсутствие Qt-дистрибутивов/модулей и путь `csv_workbench` внутри целевого site-packages.

Отдельные установленные процессы проверяют `--help`, `--version` и ошибку без TTY. Headless Pilot использует реальный установленный Textual/backend на CSV и TSV по 405 записей: автоматический формат, NULL/empty/literal NULL, переход через буфер и конец, фильтр/сортировка всего источника, правка ячейки/диапазона, Undo/Redo, поиск неподгруженной записи, экспорт 203 выбранных записей и Save As всех 405 записей. Отмена проверяет поставленную в очередь загрузку с сохранением прежнего документа и навигацией после отмены. Это не замер активной отмены большого файла.

Настоящий установленный console entry запускается через POSIX PTY либо Windows ConPTY с реальными TTY handles: предпросмотр, подтверждение Open клавиатурой, Ctrl+End/Ctrl+Home и Ctrl+Q с exit 0. Этот результат отделён от headless; настоящий SSH, пользовательские Terminal.app/Windows Terminal и все эмуляторы не объявляются проверенными.

## Локальные результаты (2026-12-27, macOS Apple Silicon)

- 255 terminal/entry/helper tests в отдельном `build/terminal-tests` без Qt: passed за 43.78 с. Включены 14 новых проверок зависимостей/desktop entry и 28 smoke-helper tests; все 213 прежних terminal tests сохранены.
- 1312 desktop/shared tests, включая нативный Cocoa subprocess: passed за 51.86 с, в другом процессе.
- Чистая установка окончательного wheel в `build/terminal-install-fixed`: passed; 14 runtime-дистрибутивов, Qt/shiboken/pywinpty отсутствуют. Все CSV/TSV headless-сценарии, реальный POSIX PTY preview → Open → Ctrl+End → Ctrl+Home → Ctrl+Q (exit 0) и desktop без Qt (exit 1, инструкция без traceback) прошли. [Машиночитаемый отчёт](local-install-report.json); локальные пути заменены обозначениями окружений.
- OpenSpec `validate --all --strict`: 4 passed, 0 failed. Ruff `check src tests scripts/check_terminal_install.py` и `git diff --check`: passed.

- Независимая установка и повторная установка wheel через `uv tool install --reinstall` в изолированных каталогах из `/private/tmp`: passed; `--help`/`--version` до и после, installed module origin и отсутствие Qt проверены. Этот отдельный прогон был до изменения только текста подсказки установки; окончательный wheel затем проверен основным harness.

## CI

Terminal workflow устанавливает wheel и проверяет headless плюс реальный PTY/ConPTY на Windows x64, Linux x64, macOS Intel и Apple Silicon. Отдельный desktop workflow выполняет shared/desktop regression и собирает прежние автономные приложения с явным `desktop` extra. Окончательные результаты точного коммита `4fe8b33` приведены ниже; оба workflow завершились success.

Пакет TUI в PyPI и новый публичный релиз в этом этапе не публикуются. CI wheel требует Python 3.12+ и не является автономным console executable.

## Первый CI и найденная гонка

Коммит `dd017c7`: [Terminal client 52155562180](https://github.com/wa-pis/csv-workbench/actions/runs/52155562180) прошёл Linux (255 tests, 66.03 с), Apple Silicon (255, 76.51 с) и Intel (255, 163.13 с), вместе с чистой установкой, headless и настоящим POSIX PTY. Во всех трёх runtime-окружениях 14 пакетов без Qt/pywinpty. Windows остановлен timeout 10 минут в существующем `test_query_dialog_filters_and_multisort_use_entire_csv_and_reset`, при Reset → `wait_idle`; до установки wheel/ConPTY он не дошёл. Этот прогон не является подтверждением Windows.

Faulthandler показал пустые executor-потоки и активный цикл `wait_idle`. Независимый минимальный subprocess воспроизвёл завершённую задачу, чей callback удаления ещё в очереди; `gather` возвращал готовый Future, а callback не получал управления. Фикс и regression проверены новым прогоном `4fe8b33`; таймаут не увеличивался.

[Desktop 52155561917](https://github.com/wa-pis/csv-workbench/actions/runs/52155561917) первоначального коммита прошёл Windows (1310 passed, 2 skipped, 226.76 с), Linux и Intel; Apple Silicon остался в очереди. Первоначальный desktop-run затем остановлен перед новым полным прогоном; окончательное подтверждение относится к `4fe8b33` с исправлением гонки.

Фикс проверен: новый subprocess-тест на старом коде завершился `TimeoutExpired` за 10.22 с; после yield внутри цикла новый тест и все 80 UI/edit/export tests прошли за 36.97 с. Ruff чистый. Окончательный wheel пересобран; повторная чистая установка, headless CSV/TSV и настоящий POSIX PTY снова passed ([обновлённый отчёт](local-install-report.json)).

## Окончательный Terminal CI для 4fe8b33

[Terminal client 52157292859](https://github.com/wa-pis/csv-workbench/actions/runs/52157292859) — success на четырёх платформах для точного `4fe8b3372b2b0a370b65bda1dfcd2a2b9cfbe43f`. Новый watchdog-тест включён в эти числа.

| Платформа | Terminal tests | Время pytest | Настоящий терминал |
| --- | --- | --- | --- |
| Windows x64 | 254 passed, 2 POSIX skipped | 103.02 с | ConPTY, реальные stdin/stdout и GetConsoleMode `[503, 7]` |
| Linux x64 | 256 passed | 75.59 с | POSIX PTY |
| macOS Intel | 256 passed | 220.07 с | POSIX PTY |
| macOS Apple Silicon | 256 passed | 77.13 с | POSIX PTY |

Все четыре артефакта скачаны и их JSON прочитаны: `status=passed`, по 14 runtime-пакетов без Qt/shiboken/pywinpty, пакет импортируется из целевого site-packages, все CSV/TSV headless-сценарии успешны. Настоящие preview/Open/Ctrl+End/Ctrl+Home/Ctrl+Q завершаются exit 0. Desktop без Qt сообщает нужный extra и exit 1 без traceback. Windows helper использует pywinpty 3.1.2, которого нет в целевом окружении. Проверены wheel metadata: Qt только в `desktop`, Textual в `tui`, pywinpty только в `dev`/Windows.

[Машиночитаемая сводка, SHA-256 и ссылки на четыре wheel-артефакта](ci-summary.json). Это CI-пакеты текущего main, а не новый публичный релиз и не автономные console-executable.

## Окончательный desktop CI для 4fe8b33

[Desktop builds 52157292775](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775) — success на четырёх платформах того же точного коммита.

| Платформа | Shared/desktop tests | Время pytest | Автономная сборка |
| --- | --- | --- | --- |
| Windows x64 | 1310 passed, 2 skipped | 223.59 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775/artifacts/17994263929) |
| Linux x64 | 1311 passed, 1 skipped | 77.28 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775/artifacts/17995461311) |
| macOS Intel | 1312 passed | 403.33 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775/artifacts/17995466150) |
| macOS Apple Silicon | 1312 passed | 131.84 с | [Артефакт](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775/artifacts/17994783667) |

Все задания собрали, проверили запуск и загрузили архивы. Обе macOS прошли обязательные source и frozen Cocoa/Accessibility smoke без участия VoiceOver; целостность macOS bundle и подпись проверены build-скриптом. Разделение extras не нарушило desktop-установку и упаковку. Терминальные и desktop tests выполнялись в разных окружениях/процессах. Новая версия и публичный релиз не публиковались.
