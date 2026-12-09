## 1. Ранний lifecycle journal

- [x] 1.1 Добавить stdlib logger с отдельным run-каталогом, events.jsonl и native-fault.log, включённый по умолчанию только на macOS до Qt/GUI imports.
- [x] 1.2 Записывать ограниченные startup metadata и стадии Qt/window/aboutToQuit/main_returned; process_exit с phase=atexit фиксировать только как достижение atexit, не завершение процесса ОС.
- [x] 1.3 Подключить sys/threading exception hooks с безопасными stack metadata, прежним поведением hooks и общим лимитом 20 подробных событий + одна summary.
- [x] 1.4 Подключить faulthandler с удержанием открытого файла до выхода; существующий обработчик/вывод сохранять без перенаправления/выключения, отмечая startup flags. Ошибки диагностики не должны менять запуск/exit code.
- [x] 1.5 Ограничить историю десятью неактивными запусками, сохраняя все live/PermissionError PID и посторонние файлы.

## 2. Проверки

- [x] 2.1 Добавить unit tests схемы/приватности, ранней инициализации, lifecycle/worker/atexit, обоих прежних hooks и лимита исключений.
- [x] 2.2 Добавить регрессии filesystem failures и retention, включая PermissionError и одновременно активные каталоги.
- [x] 2.3 Проверить реальные изолированные subprocess normal exit, uncaught exception и abort с ожидаемыми событиями/native output и exit status; пользовательский GUI не аварийно завершать.
- [x] 2.4 Выполнить целевые тесты/проверки и сохранить фактический результат; не приписывать Native Cocoa или новый релиз.

## 3. Документация и завершение

- [x] 3.1 Обновить README/ROADMAP: каталог журналов, содержание, получение последних run-файлов и корректная трактовка отсутствующего process_exit.
- [x] 3.2 Подтвердить локальную реализацию и результаты через OpenSpec, записать ограничения и подготовить этап к закрытию. Автоматизацию оставить PAUSED.

Итоговый полный offscreen-прогон: 1231 passed / 46,60 с. Проверены реальные Qt smoke и обычный event loop offscreen, abort только дочернего процесса; Ruff src/tests/scripts чист. Команды, результаты и ограничения приведены в [verification.md](verification.md).
