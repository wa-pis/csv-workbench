# Проверка диагностики macOS — 2026-12-09

## Реализация

`app_diagnostics` запускается до Qt/GUI imports. На macOS каждый процесс получает отдельный защищённый run-каталог с events.jsonl и native-fault.log; Windows/Linux по умолчанию ничего не создают. Записываются startup metadata, Qt creation, окно, aboutToQuit, возврат main и достижение atexit. Исключения main сохраняют прежнее поведение и код возврата.

Оба Python exception hooks передают прежнему обработчику исходные аргументы даже после ошибки захвата стека/записи. В JSONL нет exception messages, source lines, locals, argv или данных CSV/SQL. Подробные стеки ограничены 40 frames и 20 событиями на запуск; после них остаются summary и lifecycle events. Файлы создаются с правами 0600, run-каталог — 0700.

Native descriptor удерживается до завершения интерпретатора. Уже включённый faulthandler сохраняет прежний вывод; startup flags явно различают его и собственный capture. Retention оставляет десять неактивных запусков и все live/PermissionError PID. Ошибки файловой системы не блокируют приложение; частично созданный run-каталог удаляется best-effort без изменения exception hooks или native state.

## Локальные проверки

Среда: macOS Apple Silicon, Python 3.12.13. Команды из корня проекта:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py
.venv/bin/ruff check src tests scripts
openspec validate --all --strict
git diff --check
```

- **1231 passed за 46,60 с** в итоговом полном offscreen-прогоне.
- Ruff для src/tests/scripts и проверка whitespace прошли. Проверка всех исторических Python-артефактов в docs дополнительно обнаруживает прежний UP017 в docs/manual-checks/assets/2026-12-07/observe_completion.py; этот несвязанный файл не менялся.
- Строгая валидация OpenSpec: до архивирования **4 passed, 0 failed**, после архивирования и обновления основной спецификации **3 passed, 0 failed**.
- Реальные изолированные процессы проверяют normal exit, uncaught Python exception, threading exception, abort/SIGABRT и удерживающий процесс non-daemon worker. Abort выполняется только в тестовом дочернем процессе с выключенным core dump. Native stack присутствует, выдуманного process_exit после abort нет.
- Отдельные реальные offscreen-запуски Qt проверяют smoke и обычный event loop: Qt creation, window_shown, about_to_quit обычного приложения, main_returned и process_exit. Настройки и recovery изолированы во временном каталоге.
- Регрессии покрывают write failure, недоступный root, ошибки первого/второго fdopen и создания второго файла, закрытие дескрипторов и удаление частичного каталога, прежние hooks, их forwarding при ошибке capture, лимиты, privacy, уникальные run-файлы, retention active/PermissionError/некорректных PID и сохранение посторонних файлов/символических ссылок.

## Границы доказательства

`process_exit` с `phase=atexit` означает достижение atexit, не завершение процесса ОС: сбой поздней финализации ещё возможен. `about_to_quit` и `main_returned` также не доказывают исчезновение процесса. Отсутствие atexit бывает после SIGKILL, потери питания, ошибки записи или сбоя до Python; оно не определяет причину системного сообщения.

Причина прежнего «The application is not open anymore» **не установлена**. Пользовательское открытое приложение не завершалось аварийно и не использовалось для crash-инжекций. Локальный полный прогон исключает native Cocoa test, чтобы не менять фокус открытого пользовательского окна; обязательные source/frozen Cocoa проверки остаются в CI обеих macOS. В этот локальный unit-прогон ручная GUI/VoiceOver-приёмка и новый публичный релиз не входили.

Реализация доступна в main после commit/push; опубликованные пакеты v0.2.0 остаются без неё. Автоматизация остаётся PAUSED.

## Ручная проверка автономной сборки

[Отчёт Apple Silicon 3728611 от 2026-12-09](../../../../docs/manual-checks/2026-12-09-arm64-app-lifecycle.md): точный CI-артефакт скачан, его digest, ARM64 и подпись проверены. Два запуска штатно завершены через ⌘Q с полной цепочкой из семи событий и отдельно подтверждённым исчезновением PID. Третий оставлен работающим с новым PID/каталогом и только четырьмя startup events. Журналы валидны, разрешения 0700/0600, native-файлы пустые, Python ошибок нет; контрольные суммы пользовательских настроек не изменились. Системный alert не наблюдался; это проверка нормального lifecycle, не доказанное исправление его прежней причины.
