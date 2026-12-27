# Проверка package-terminal-client

## Метод

Изменение разделяет зависимости общего движка, TUI и desktop. Новых алгоритмов обработки CSV нет; повторные замеры 5/20 млн строк для пакетирования не выполнялись. Предыдущие [замеры TUI](../archive/2026-12-27-open-csv-in-terminal/benchmarks.md) сохраняют свои ограничения.

Проверка установки собирает wheel и обычным resolver устанавливает `[tui]` в новый venv без системных site-packages. `--no-deps` не используется. Helper и целевой Python — разные окружения; Windows-only pywinpty остаётся в helper. Целевой процесс запускается с `-I`, из временной папки вне checkout, без PYTHONPATH. Проверяются installed metadata, отсутствие Qt-дистрибутивов/модулей и путь `csv_workbench` внутри целевого site-packages.

Отдельные установленные процессы проверяют `--help`, `--version` и ошибку без TTY. Headless Pilot использует реальный установленный Textual/backend на CSV и TSV по 405 записей: автоматический формат, NULL/empty/literal NULL, переход через буфер и конец, фильтр/сортировка всего источника, правка ячейки/диапазона, Undo/Redo, поиск неподгруженной записи, экспорт 203 выбранных записей и Save As всех 405 записей. Отмена проверяет поставленную в очередь загрузку с сохранением прежнего документа и навигацией после отмены. Это не замер активной отмены большого файла.

Настоящий установленный console entry запускается через POSIX PTY либо Windows ConPTY с реальными TTY handles: предпросмотр, подтверждение Open клавиатурой, Ctrl+End/Ctrl+Home и Ctrl+Q с exit 0. Этот результат отделён от headless; настоящий SSH, пользовательские Terminal.app/Windows Terminal и все эмуляторы не объявляются проверенными.

## Локальные результаты (2026-12-27, macOS Apple Silicon)

- 255 terminal/entry/helper tests в отдельном `build/terminal-tests` без Qt: passed за 43.78 с. Включены 14 новых проверок зависимостей/desktop entry и 28 smoke-helper tests; все 213 прежних terminal tests сохранены.
- 1312 desktop/shared tests, включая нативный Cocoa subprocess: passed за 51.86 с, в другом процессе.
- Чистая установка окончательного wheel в `build/terminal-install-final`: passed; 14 runtime-дистрибутивов, Qt/shiboken/pywinpty отсутствуют. Все CSV/TSV headless-сценарии, реальный POSIX PTY preview → Open → Ctrl+End → Ctrl+Home → Ctrl+Q (exit 0) и desktop без Qt (exit 1, инструкция без traceback) прошли. [Машиночитаемый отчёт](local-install-report.json); локальные пути заменены обозначениями окружений.
- OpenSpec `validate --all --strict`: 4 passed, 0 failed. Ruff `check src tests scripts/check_terminal_install.py` и `git diff --check`: passed.

- Независимая установка и повторная установка wheel через `uv tool install --reinstall` в изолированных каталогах из `/private/tmp`: passed; `--help`/`--version` до и после, installed module origin и отсутствие Qt проверены. Этот отдельный прогон был до изменения только текста подсказки установки; окончательный wheel затем проверен основным harness.

## CI

Terminal workflow устанавливает wheel и проверяет headless плюс реальный PTY/ConPTY на Windows x64, Linux x64, macOS Intel и Apple Silicon. Отдельный desktop workflow выполняет shared/desktop regression и собирает прежние автономные приложения с явным `desktop` extra. Результаты точного отправленного коммита будут добавлены после завершения всех jobs.

Пакет TUI в PyPI и новый публичный релиз в этом этапе не публикуются. CI wheel требует Python 3.12+ и не является автономным console executable.
