# Диагностика фокуса Cocoa — 12 декабря 2026

## Исходные наблюдения

Источник — сохранённая [проверка точного пакета 66359b5](../../../../docs/manual-checks/2026-12-09-arm64-app-lifecycle-66359b5.md) и исходные stdout/stderr рядом с её отчётом. Документы и снимки той проверки не изменяются.

- Прямой Cocoa, PID 57302: после native walk №10, в начале открытия pinned column 0 при offset 180000, окно уже неактивно. Проверка активации завершилась `native test window did not become active` до вызова `edit()`.
- LaunchServices, PID 59644: на том же pinned/offset активация завершилась успешно в 1,785574 с; после dispatch, в 1,798837 с, окно неактивно, фокус отсутствует и видимых редакторов нет. Между этими наблюдениями 13,263 мс. Старый `editor-created` после dispatch не доказывает, что редактор вообще был создан, и не различает создание с ранним закрытием.
- Последующие два запуска неизменного binary завершились с 16 native walks каждый. Успешные повторы не устанавливают причину прежней деактивации.
- Оба ранних отказа — assertions отдельного smoke с `main_raised`/`python_exception`/`process_exit`. Они не доказывают самопроизвольное падение обычного приложения и не объясняют сообщение macOS «The application is not open anymore».

## Изменения и проверки

В `accessibility_smoke.py` временный observer охватывает всю контрольную широкую таблицу. Он пишет события активации/фокуса собственного окна, технические child-events viewport без опроса child, первое безопасное обнаружение редактора, close/commit стандартного delegate и уничтожение. Фазы до/после активации, edit, dispatch, прокрутки и собственного cleanup разделены. Observer возвращает False из eventFilter и отключает фильтр/соединения при нормальном завершении и исключении.

Запись `editor-observed` — первое безопасное обнаружение после возврата edit либо в delegate close/commit, а не время конструктора. Ранние Show/FocusIn до регистрации редактора ему не атрибутируются; focusChanged может содержать фиксированную роль `other`. Если редактор полностью создан и уничтожен синхронно внутри edit без delegate-сигнала, диагностика не отличает это от отсутствия создания. Доказуемый сценарий раннего закрытия — редактор виден в editor-edit-after, но закрыт при первом dispatch.

32 целевых теста (`test_accessibility_smoke_diagnostics.py`, `test_accessibility.py`, `test_keyboard_trace.py`) прошли за 1,07 с. Новые 12 кейсов проверяют оба pane, реальный Escape при первом dispatch с сохранённой assertion, отсутствие редактора, commit, ошибки активации, исключение/позднее уничтожение, порядок и приватность. Стандартные delegates и модель сохранены. Полный `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py` прошёл: **1247 passed / 43,75 с**. Ruff изменённых Python-файлов, `git diff --check` и OpenSpec strict прошли (4 passed, 0 failed до архивации).

При разработке теста подмена Qt virtual edit для no-create давала native exit 139 на следующем создании observer; одиночный следующий тест проходил. Scoped undo сам по себе сбой не устранил. После замены подмены на реальные `model.editable=False` минимальная последовательность прошла (3 passed / 0,33 с); отдельно 10 циклов no-create/observer/DeferredDelete в одном процессе завершились с кодом 0. Не помогшие изменения lifetime observer убраны. Это изменение тестового harness, не установленная причина исторического macOS-сбоя. Исходный traceback сохранён локально в `/private/tmp/csv-focus-observer-pre-fix.log`; внутреннюю причину PySide по одному Python stack не объявляем.

Нарушение поведения обычного приложения не воспроизведено; его runtime, delegate и правила фокуса не менялись. Предшествующее документационное закрытие Preview `4f8ee6868b248055511dd66871c556595ffbef5f` прошло [CI 48872071809](https://github.com/wa-pis/csv-workbench/actions/runs/48872071809) на всех четырёх платформах; новый observer принят отдельно ниже.

## Приёмка точного коммита

[Desktop builds 48874372185](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185), SHA `672f4533ead7565818c454300371bcc184ecd208`, attempt 1: все четыре задания success без повторов. В каждом прошли pytest, PyInstaller, frozen smoke и публикация артефакта. На обеих macOS дополнительно подтверждены версия/подпись пакета и настоящий source/frozen Cocoa при неизменном внешнем лимите 60 секунд. [Машинная сводка](ci-verification.json) сохраняет jobs/steps, точный SHA и digest каждого артефакта.

| Платформа | Pytest | Автономный артефакт |
| --- | --- | --- |
| Windows x64 | 1246 passed, 2 skipped / 187,17 с | [16569992053](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185/artifacts/16569992053) |
| Linux x64 | 1247 passed, 1 skipped / 74,78 с | [16568996844](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185/artifacts/16568996844) |
| macOS Intel | 1248 passed / 328,12 с | [16568403702](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185/artifacts/16568403702) |
| macOS Apple Silicon | 1248 passed / 138,01 с | [16567913886](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185/artifacts/16567913886) |

В обоих frozen Cocoa журналах по 303 focus-events со строгой последовательностью 1…303, девять успешных циклов редактора (пять main / четыре pinned), все 24 результата ожидания active/focused успешны. Каждый редактор виден после edit и dispatch, ready имеет фокус; cleanup/уничтожение и observer-stop записаны. Все 16 native walks завершены, настоящий CSV worker отменён, fixture/table очищены. Максимум native walk: Intel 2,4339 с, ARM 0,2157 с; отмена worker — 432,1 / 2,56 мс. Последняя фаза observer-stop — 19,7818 / 7,5287 с соответственно; внутренний clock не включает импорт и холодный запуск процесса.

Этап закрыт по результатам диагностики и проверок. Причина исторической деактивации остаётся неизвестной; успешные source/frozen прогоны не объявляются её исправлением.

## Границы

Offscreen Qt-регрессии не подтверждают нативную активацию; её проверяют source и frozen Cocoa на обеих архитектурах macOS. Нативные assertions, CSV worker/отмена, ограниченная иерархия и внешний лимит 60 секунд сохраняются. Новая ручная GUI-приёмка обычного приложения для диагностического изменения smoke не требуется. VoiceOver остаётся явно отложенным.
