# Разбор журналов запуска macOS — 12 декабря 2026

## Область и момент проверки

Срез выполнен **2026-12-11 21:14:49 UTC**, то есть 12 декабря 01:14:49 Europe/Samara. Проверены только распознанные run-каталоги `~/Library/Logs/CSV Workbench/`, их `events.jsonl`/`native-fault.log` и имена соответствующих `.ips`/`.crash` в пользовательском и системном DiagnosticReports, включая непосредственно Retired. Символические ссылки не обходились; чужие crash reports, общий system log, пользовательские CSV/настройки и process arguments не читались. GUI не запускался.

[Машинный снимок](evidence.json) содержит минимальные metadata, события, UTC, hashes исходных журналов, проверки валидности/монотонности и точную область поиска. Он не копирует executable/entrypoint paths из lifecycle и не содержит данных документов.

## Наблюдаемые результаты

Доступны десять сохранённых run-каталогов. Во всех JSONL валиден, PID совпадает с run-id, UTC и elapsed не убывают; файл не менялся во время чтения. Права всех каталогов 0700, обоих файлов 0600. Все десять PID независимо проверены через `os.kill(pid, 0)` и отсутствовали во время этого среза; process arguments не запрашивались.

| Группа | PID | Свидетельство |
| --- | --- | --- |
| Пять обычных запусков | 40679, 40773, 40859, 60054, 61815 | Полная цепочка startup → qt_create_start → qt_create_end → window_shown → about_to_quit → main_returned → process_exit. Main вернул 0, atexit записан, Python exceptions 0, write_failed false. |
| Три успешных самотеста | 57301, 59981, 59984 | Main вернул 0, atexit записан без Python exceptions. Отсутствие about_to_quit в этом CLI-пути ожидаемо. |
| Два известных отказа Cocoa smoke | 57302, 59644 | main_raised → python_exception типа builtins.AssertionError → atexit с return_code null и python_exceptions 1. Это прежние assertions отдельного smoke, а не наблюдение самопроизвольного падения обычного приложения. |

Все десять `native-fault.log` имеют размер 0 байт. Во всех четырёх проверенных каталогах DiagnosticReports/Retired поиск имён CSV Workbench завершился без ошибки и без подходящих `.ips`/`.crash`. Это ограниченное отсутствие доступного свидетельства, а не доказательство отсутствия любого сбоя.

## Позднее завершение PID 61815

Прежний [отчёт 66359b5](../../../../docs/manual-checks/2026-12-09-arm64-app-lifecycle-66359b5.md) и сохранённый четырёхсобытийный снимок `run-61815-ms9dl5nd` остаются прежними: в момент того наблюдения процесс был жив. Первые четыре записи нынешнего исходного журнала побайтно совпадают со старым снимком, включая startup UTC и PID; это дополнение того же run, а не идентификация по одному переиспользуемому PID.

В новом срезе к ним добавлены about_to_quit, main_returned с кодом 0 и `process_exit phase=atexit` в **2026-12-10 18:54:46.547662 UTC** (22:54:46 Europe/Samara). Последняя запись содержит python_exceptions 0 и write_failed false. Сейчас PID отсутствует. Это три разных факта: возврат main, достижение atexit и более позднее независимое отсутствие PID. Отдельный OS exit status запущенного через LaunchServices приложения не получен; exit 0 команды `open` относится к launcher.

## Вывод и ограничения

В доступном срезе нет воспроизводимого дефекта обычного запуска или завершения, поэтому runtime не менялся и новый fix/regression не добавлялся. Причина исходного сообщения «The application is not open anymore» **остаётся неизвестной**. Журналирование уже работает; этот этап фиксирует результаты расследования, а не исправление неизвестного сбоя.

Нет точного времени или запускающего действия для исходного OS alert. Retention оставляет десять неактивных запусков; более старые свидетельства могли быть удалены. Пустой native log не исключает сбой до logger, SIGKILL, иной владелец faulthandler или утраченное свидетельство. Поиск не читал generic Python reports, чужие приложения, общий system log или иные подкаталоги. Успешные source/frozen Cocoa и обычные Quit/reopen не объясняют исторический alert.

## Проверки

Проверки snapshot подтверждают пять полных normal chains, три успешных selftests, два AssertionError selftests, нулевой native output, отсутствие подходящих crash filenames, стабильность файлов и побайтное сохранение старого снимка. Независимый review сводки и прежних assets подтвердил согласованность и границы выводов. OpenSpec strict прошёл (4 passed, 0 failed), локальные ссылки и git diff проверены, старые snapshots не изменены.

Это документационное изменение: полный pytest прошёл на неизменном runtime перед ним (1247 ненативных локально, CI 672f453 четырёх платформ); повторная GUI-проверка и новые тесты, зеркалящие отчёт, не нужны. Собственный CI отчёта принят ниже.

## CI и закрытие расследования

[Desktop builds 48877668345](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345) для точного SHA `ee45eeb17d88050c7534991e81d8e45db68a1ba1`, push/main, attempt 1: все четыре задания success без повторов. В каждом прошли pytest, PyInstaller, frozen smoke и upload; обе macOS подтвердили source/frozen Cocoa, версию 0.2.0 и подпись пакета. Четыре непустых неистёкших артефакта имеют нужный head SHA. [Машинная сводка](ci-verification.json) сохраняет jobs/steps, digest и отдельно успешный CI закрытия предыдущего этапа `3aef1dd` ([48876782550](https://github.com/wa-pis/csv-workbench/actions/runs/48876782550), также attempt 1 и четыре платформы).

| Платформа | Pytest | Автономный артефакт |
| --- | --- | --- |
| Windows x64 | 1246 passed, 2 skipped / 268,90 с | [16571820239](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345/artifacts/16571820239) |
| Linux x64 | 1247 passed, 1 skipped / 105,52 с | [16570981028](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345/artifacts/16570981028) |
| macOS Intel | 1248 passed / 378,49 с | [16570362563](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345/artifacts/16570362563) |
| macOS Apple Silicon | 1248 passed / 90,61 с | [16570687309](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345/artifacts/16570687309) |

В обоих frozen Cocoa журналах по 303 последовательных focus-events, девять editor cycles и 16 завершённых native walks. Worker отменён, fixture/table cleanup и observer-stop завершены. Отмена ARM/Intel — 6,89/6,32 мс, последний внутренний timestamp — 4,583/18,012 с; внутренние фазы не включают холодный запуск, внешний лимит 60 секунд сохранён. Историческая причина OS alert этим не устанавливается.

Расследование закрыто как завершённый ограниченный разбор с неизвестной причиной, без runtime fix. После отправки документационного закрытия автоматизации оставлена только проверка CI этого финального коммита на четырёх платформах и остановка. Новые этапы и повторные GUI-прогоны не добавляются.

VoiceOver остаётся явно отложенным. Новый публичный релиз и новые функции не выполнялись.
