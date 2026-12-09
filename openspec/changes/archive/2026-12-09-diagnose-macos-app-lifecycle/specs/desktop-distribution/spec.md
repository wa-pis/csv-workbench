## ADDED Requirements

### Requirement: Журнал жизненного цикла macOS

Приложение SHALL по умолчанию только на macOS инициализировать stdlib-журнал до импорта Qt и основного GUI. Каждый запуск SHALL использовать отдельный каталог `~/Library/Logs/CSV Workbench/run-<pid>-<random>/` с `events.jsonl` и `native-fault.log`. Ошибки диагностики SHALL NOT блокировать GUI или изменять exit code приложения.

#### Scenario: Ранний запуск и безопасные метаданные

- **WHEN** начинается macOS-процесс приложения
- **THEN** startup фиксирует UTC, PID/PPID, версию приложения, архитектуру, Python, frozen, sys.executable и resolved entrypoint
- **AND** журнал не содержит argv, путей CSV, SQL или значений ячеек
- **AND** Windows/Linux не включают эту диагностику по умолчанию

#### Scenario: Возврат main и выход процесса различаются

- **WHEN** создаётся Qt application, становится готово окно, испускается aboutToQuit и возвращается main
- **THEN** этапы записываются отдельно от process_exit с phase=atexit, который означает достижение atexit handler, а не уже завершившийся процесс ОС
- **AND** живые workers могут удерживать процесс после main_returned без ложной записи о его завершении
- **AND** отсутствие process_exit не объявляется доказательством crash, включая SIGKILL, потерю питания и сбой до Python

### Requirement: Безопасная регистрация Python и native сбоев

Диагностика SHALL перехватывать sys.excepthook/threading.excepthook и сохранять только тип исключения и filename/line/function его stack frames, без exception message, source или locals. Прежнее поведение hooks SHALL сохраняться. Если native faulthandler ещё не включён, диагностика SHALL использовать для него отдельный удерживаемый открытым файл до выхода. Уже включённый faulthandler SHALL сохранять прежний обработчик и вывод без перенаправления или выключения.

#### Scenario: Исключение Python

- **WHEN** исключение достигает системного или threading exception hook
- **THEN** собственный журнал записывает безопасные metadata и вызывает прежний hook с прежними аргументами даже при ошибке журналирования
- **AND** за один запуск сохраняется не более 20 подробных Python exception records и одной summary о подавлении следующих

#### Scenario: Faulthandler был включён раньше

- **WHEN** faulthandler включён до инициализации диагностики
- **THEN** прежний обработчик и вывод сохраняются без перенаправления или выключения
- **AND** startup содержит native_fault_capture=False и faulthandler_preexisting=True, не приписывая новый native output собственному файлу

#### Scenario: Native fatal signal

- **WHEN** изолированный тестовый subprocess получает abort после инициализации диагностики, включившей собственный faulthandler
- **THEN** native-fault.log содержит свидетельство fatal signal и стеки
- **AND** отсутствие process_exit не подменяется выдуманной причиной прежнего macOS OS alert

### Requirement: Ограниченное хранение журналов без удаления активных запусков

Диагностика SHALL оставлять десять старых неактивных run-каталогов и все активные. Активность SHALL проверяться через os.kill(pid, 0), причём PermissionError SHALL трактоваться как живой процесс. Удаление SHALL затрагивать только собственные распознанные run-каталоги.

#### Scenario: Очистка истории при живых процессах

- **WHEN** старых неактивных запусков больше десяти
- **THEN** лишние неактивные каталоги удаляются, а каталоги live/PermissionError PID и посторонние файлы сохраняются
- **AND** ошибка удаления не мешает приложению запускаться и завершаться с прежним статусом

#### Scenario: Проверка без аварии пользовательского GUI

- **WHEN** проверяется диагностика
- **THEN** unit tests покрывают приватность, hooks, lifecycle, лимиты, filesystem failures и retention
- **AND** normal exit, uncaught exception и abort проверяются в настоящих изолированных subprocess, без crash-инжекций в пользовательское приложение
