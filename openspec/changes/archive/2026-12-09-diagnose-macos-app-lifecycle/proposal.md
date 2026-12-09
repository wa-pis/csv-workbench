## Why

После системного сообщения macOS о неожиданном завершении приложения недостаточно данных, чтобы установить причину. Нужен небольшой постоянный журнал, который различает запуск, возврат из Qt/main, достижение atexit и наблюдаемый сбой. Отсутствие последней записи само по себе не доказывает crash; этот этап не объявляет причину прежнего OS alert исправленной.

## What Changes

- Включить по умолчанию только на macOS раннюю stdlib-диагностику до импорта Qt/основного GUI.
- Для каждого запуска создавать `~/Library/Logs/CSV Workbench/run-<pid>-<random>/events.jsonl` и `native-fault.log`: lifecycle, безопасные Python traceback metadata и native faulthandler.
- Различать `main_returned` и `process_exit` с `phase=atexit` как достижение atexit, не завершение процесса ОС; сохранять поведение прежних exception hooks и приложения при ошибках журналирования.
- Если faulthandler уже включён, сохранить его обработчик/вывод без перенаправления или выключения; startup отметить `native_fault_capture=False`, `faulthandler_preexisting=True`.
- Ограничить Python exception records и хранение неактивных запусков, сохраняя все каталоги живых процессов.
- Добавить unit/subprocess-регрессии normal exit, uncaught exception и abort; описать получение журналов и границы доказательства.

## Impact

- Affected specs: `desktop-distribution`.
- Affected code: ранний entrypoint, отдельный stdlib lifecycle logger, Qt/main lifecycle hooks, unit/subprocess tests; README и ROADMAP.
- Windows/Linux не получают включённую по умолчанию диагностику. Новая зависимость не требуется.
- Native Cocoa-проверка и новый публичный релиз не входят в обещанный результат. Автоматизация остаётся PAUSED.
