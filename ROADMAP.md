# CSV Workbench — roadmap

Локальное Python-приложение с desktop-интерфейсом и терминальным просмотром CSV/TSV на macOS, Windows и Linux. Исходные файлы меняются только при явном сохранении. Базовый стек: Python 3.12+, uv, PySide6, Textual, DuckDB, Polars, pytest и Ruff.

## Текущий статус

Текущий публичный desktop-релиз — **v0.2.1**. В `main` через OpenSpec реализованы терминальные сценарии CSV/TSV: просмотр, фильтры AND/OR, составная сортировка, выбор столбцов, поиск, unique с частотами, экспорт выборки, правки ячеек/диапазонов, Undo/Redo и Save / Save As всего CSV. Все пять утверждённых терминальных этапов закрыты: добавлена независимая установка TUI без Qt через wheel/uv tool; чистая установка и настоящий PTY/ConPTY-запуск подтверждены на четырёх платформах. Терминальный клиент остаётся в main и CI-пакетах, отдельный публичный релиз пока не выпущен. Ниже сохранены план и история завершённых этапов с результатами проверок и их ограничениями.

## Терминальный клиент CSV/TSV — план и результаты

Цель направления — таблица и команды прямо в терминале, в том числе для работы через SSH. Установленный клиент проверен headless и через POSIX PTY / Windows ConPTY на четырёх платформах; реальный SSH-сеанс пока не проверен. Клиент использует существующий движок DuckDB/Polars и общие правила формата, выборки и правок. Запуск существующего desktop-приложения из командной строки не является терминальным клиентом.

| Порядок | Этап | Результат | Статус |
| --- | --- | --- | --- |
| 1 | [`open-csv-in-terminal`](openspec/changes/archive/2026-12-27-open-csv-in-terminal/proposal.md) | Отдельная команда запуска TUI, открытие CSV/TSV с настройкой формата, ограниченный буфер строк и столбцов, навигация по всему файлу, статистика, фоновое чтение и отмена. Юнит-тесты и проверки терминального интерфейса без GUI. | Закрыт; 49 terminal tests, CI четырёх платформ. [Замеры](openspec/changes/archive/2026-12-27-open-csv-in-terminal/benchmarks.md) · [Проверка](openspec/changes/archive/2026-12-27-open-csv-in-terminal/verification.md) |
| 2 | [`filter-sort-csv-in-terminal`](openspec/changes/archive/2026-12-27-filter-sort-csv-in-terminal/proposal.md) | AND/OR-фильтры и составная строковая сортировка всей выборки, включая неподгруженные строки и столбцы; дисковый результат, ограниченное окно, статистика, фон и отмена. | Закрыт; 97 terminal tests на каждой платформе, 1298 shared/desktop локально, [CI четырёх платформ](https://github.com/wa-pis/csv-workbench/actions/runs/52119317720). Сквозной сценарий 1 млн строк с активной отменой. [Проверка](openspec/changes/archive/2026-12-27-filter-sort-csv-in-terminal/verification.md) |
| 3 | [`query-csv-in-terminal`](openspec/changes/archive/2026-12-27-query-csv-in-terminal/proposal.md) | Выбор столбцов, поиск, unique с частотами и экспорт всей текущей выборки, включая неподгруженные строки; фон и отмена. | Закрыт; 154 terminal tests на каждой платформе, сквозной сценарий 1 млн строк. [CI точного `376ad9b`](https://github.com/wa-pis/csv-workbench/actions/runs/52142502378/attempts/2) прошёл на Windows, Linux, macOS Intel и Apple Silicon; один адресный повтор ARM после инфраструктурной отмены. Все четыре артефакта доступны. [Проверка и ограничения](openspec/changes/archive/2026-12-27-query-csv-in-terminal/verification.md) |
| 4 | [`edit-csv-in-terminal`](openspec/changes/archive/2026-12-27-edit-csv-in-terminal/proposal.md) | Редактирование ячеек и диапазонов через общий слой правок, Undo/Redo, Save / Save As всего CSV, отдельный экспорт выборки и защита при внешнем изменении источника. | Закрыт; 213 terminal tests на каждой платформе, сквозной сценарий 1 млн строк. [CI точного `93debb3`](https://github.com/wa-pis/csv-workbench/actions/runs/52150370396) прошёл на Windows, Linux, macOS Intel и Apple Silicon, все четыре desktop-артефакта доступны. [Проверка и ограничения](openspec/changes/archive/2026-12-27-edit-csv-in-terminal/verification.md) |
| 5 | [`package-terminal-client`](openspec/changes/archive/2026-12-27-package-terminal-client/proposal.md) | Установка терминального клиента без Qt, проверка запуска в терминалах Windows/Linux/macOS Intel и Apple Silicon, инструкция для SSH и решение об автономных console-сборках. | Закрыт; [Terminal CI](https://github.com/wa-pis/csv-workbench/actions/runs/52157292859) точного `4fe8b33` прошёл на четырёх платформах: 256 tests (Windows 254 + 2 POSIX skipped), чистый wheel без Qt, настоящий PTY/ConPTY. [Desktop CI](https://github.com/wa-pis/csv-workbench/actions/runs/52157292775) тоже success на всех четырёх ОС/архитектурах. Исправлена гонка завершённых задач, добавлены 43 regression cases. [Проверка и пакеты](openspec/changes/archive/2026-12-27-package-terminal-client/verification.md) |

Исходный CSV меняется только при явном Save / Save As. Интерфейс хранит ограниченное окно, тяжёлые операции выполняются в фоне с отменой и покрыты тестами. Для изменений обработки больших файлов требуются замеры времени, RSS и временного диска на 5 и 20 млн строк; пакетирование не меняет алгоритмы и не требовало повторных замеров. Общий backend сохраняет одинаковую обработку формата, Unicode, NULL и пустой строки в обоих клиентах.

## Полировка терминального открытия

| Этап | Результат | Статус |
| --- | --- | --- |
| [`defer-terminal-open-validation`](openspec/changes/defer-terminal-open-validation/proposal.md) | Нейтральный новый диалог и ввод пути; явная проверка Preview/Enter/Open, защита пустых действий и запоздавших ошибок, автоматический preview настроек после успешного чтения. | Исправление `86e65c0` в main; 267 локальных тестов прошли. Terminal CI Linux/Windows/Intel и Desktop CI Linux/Windows success; оставшиеся macOS-задания ждут runner. [Промежуточная проверка](openspec/changes/defer-terminal-open-validation/verification.md); этап остаётся открытым до полного CI. |

## Завершённые desktop-релизы и этапы

**[v0.1.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.1.0) выпущен 16 ноября 2026 года.** Первый публичный релиз включает просмотр и редактирование CSV/TSV, фильтры, сортировку, уникальные значения, настраиваемый экспорт и сессии вкладок. В релизе доступны автономные сборки для Windows x64, Linux x64, macOS Intel и macOS Apple Silicon. [CI релизного коммита](https://github.com/wa-pis/csv-workbench/actions/runs/43760681420) прошёл на всех четырёх платформах.

**[v0.2.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.0) выпущен 9 декабря 2026 года.** Четыре автономных пакета и SHA256SUMS опубликованы; [CI точного релизного коммита](https://github.com/wa-pis/csv-workbench/actions/runs/48272431359) и [публичная сверка скачиваний](docs/releases/v0.2.0-verification.md) пройдены. VoiceOver не проверен.

## Выпуск v0.2.1 — завершён 2026-12-15

**[v0.2.1](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.1) выпущен 15 декабря 2026 года.** Безопасная перезагрузка CSV, журналы жизненного цикла macOS и стабилизация включены в четыре автономных пакета. Релизный коммит `7356f186178dbb8f7f306c097b0ec806970a75d7`, [CI точного SHA](https://github.com/wa-pis/csv-workbench/actions/runs/49567698038) четырёх платформ, архитектуры/версии и SHA256SUMS пакетов подтверждены; [повторные публичные скачивания](docs/releases/v0.2.1-verification.md) проверены. [Этап OpenSpec](openspec/changes/archive/2026-12-15-release-v0-2-1/proposal.md) закрыт.

## Безопасная перезагрузка CSV — завершена 2026-12-15

| Этап | Критерий готовности | Статус |
| --- | --- | --- |
| [`reload-externally-changed-csv`](openspec/changes/archive/2026-12-15-reload-externally-changed-csv/proposal.md) | Обнаружение внешнего изменения, замены и удаления CSV/TSV; явная отменяемая перезагрузка с сохранением формата, фильтров, сортировки и совместимой раскладки. Несохранённые правки защищены подтверждением и сохраняются при ошибке/отмене; новая ревизия принимается целиком, без смешивания данных. Юнит-тесты, коммит и пуш. | Закрыт; [48 новых и 1295 полных локальных тестов](openspec/changes/archive/2026-12-15-reload-externally-changed-csv/verification.md), коммит `b1459ec` отправлен в main; [CI четырёх платформ](https://github.com/wa-pis/csv-workbench/actions/runs/49480187724) с первой попытки, standalone/frozen/native macOS и четыре артефакта проверены. [Ручная ARM-приёмка `ecb75a2` на 5 млн строк](docs/manual-checks/2026-12-15-arm64-external-reload-ecb75a2.md): фильтр/сортировка, защита правки, отказ и активная отмена Reload, успешный повтор и штатный Quit пройдены. [Свежая приёмка точного `90e5fe0`](docs/manual-checks/2026-12-15-arm64-external-reload-90e5fe0.md) повторила эти сценарии на новой рабочей копии 5 млн × 8 — PASS |

Этап завершён и включён в публичный релиз v0.2.1.

## Стабилизация после CI — 2026-12-12

План стабилизации после отчёта `66359b5` охватывал наблюдавшиеся сбои и диагностику. Все три этапа завершены; их результаты включены в v0.2.1.

| Порядок | Этап | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1 | [`stabilize-csv-replace-preview`](openspec/changes/archive/2026-12-12-stabilize-csv-replace-preview/proposal.md) | Интеграционная проверка замены ожидает фактическую фоновую задачу; управляемые регрессии подтверждают доступность UI, отмену, отсутствие позднего результата и диагностику ошибки, сохраняя проверку всех строк, правок и одного Undo. | Закрыт; [10 целевых и 1235 полных локальных тестов](openspec/changes/archive/2026-12-12-stabilize-csv-replace-preview/verification.md), [CI 0abdb24](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939) с первой попытки и четыре автономных артефакта проверены; production сохранён |
| 2 | [`diagnose-macos-window-focus`](openspec/changes/archive/2026-12-12-diagnose-macos-window-focus/proposal.md) | Зафиксировать порядок смены активации/фокуса и создания/закрытия редактора в Cocoa smoke без текста ячеек; сохранить assertions, нативный обход и лимит 60 с. Поведение менять при доказанном дефекте. | Закрыт; [32 целевых и 1247 полных ненативных тестов](openspec/changes/archive/2026-12-12-diagnose-macos-window-focus/verification.md), [CI 672f453](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185) четырёх платформ с первой попытки, source/frozen Cocoa и четыре артефакта проверены; причина исторической деактивации остаётся неизвестной |
| 3 | [`triage-macos-launch-failures`](openspec/changes/archive/2026-12-12-triage-macos-launch-failures/proposal.md) | Сопоставить только журналы и crash reports CSV Workbench; исправить воспроизводимый дефект с регрессией либо сохранить конкретные наблюдения и границы, не объявляя неизвестную причину исправленной. | Закрыт как ограниченный разбор; [срез десяти запусков](openspec/changes/archive/2026-12-12-triage-macos-launch-failures/verification.md) и новый конец PID 61815 сохранены отдельно, [CI ee45eeb](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345) четырёх платформ прошёл с первой попытки. Воспроизводимый дефект не найден, причина OS alert остаётся неизвестной |

Три этапа конечного плана закрыты в OpenSpec; изменения отправлены в main, CI точных коммитов и автономные артефакты четырёх платформ проверены. Документационное закрытие и заключительные проверки CI завершены.

## После v0.2.0 — диагностика macOS

| Этап | Критерий готовности | Статус |
| --- | --- | --- |
| [`diagnose-macos-app-lifecycle`](openspec/changes/archive/2026-12-09-diagnose-macos-app-lifecycle/proposal.md) | Ранний stdlib-журнал startup/Qt/window/aboutToQuit/main_returned и отдельного atexit process_exit; безопасные Python hooks, native faulthandler, retention десяти неактивных запусков с сохранением активных. Unit tests и реальные изолированные subprocess normal/uncaught/abort, ошибки FS не мешают приложению. | Закрыт; [проверки](openspec/changes/archive/2026-12-09-diagnose-macos-app-lifecycle/verification.md), [CI 3728611](https://github.com/wa-pis/csv-workbench/actions/runs/48280957589) четырёх платформ и [ручной ARM lifecycle](docs/manual-checks/2026-12-09-arm64-app-lifecycle.md) пройдены: два штатных выхода и повторное открытие, журналы и PID проверены. Включено в публичные пакеты v0.2.1. Причина прежнего OS alert не установлена |

Дополнительная [проверка точного ARM-пакета 66359b5](docs/manual-checks/2026-12-09-arm64-app-lifecycle-66359b5.md) завершена: offscreen и два Cocoa-самотеста прошли; ранние ошибки фокуса сохранены в отчёте. После выполненного пользователем Quit подтверждены все семь событий и исчезновение PID; повторное открытие создало новый процесс и отдельный журнал. Визуальная CUA-приёмка в этот прогон не входила.

Этот этап собирает данные о следующем запуске/сбое, а не объявляет неподтверждённое исправление; отсутствие process_exit не является доказательством crash. Последующий план стабилизации выше также завершён.

## v0.2: повседневная работа с CSV

### Завершение v0.2 — план закрыт

План завершения v0.2 включал проверки, оптимизацию больших файлов и выпуск v0.2.0. Работы выполнены через OpenSpec с тестами, commit/push и CI точных коммитов на четырёх платформах; отменённая проверка исключена из плана. Автоматизация остановлена после выполнения конечного плана.

| Порядок | Этап | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1 | [`cache-mixed-csv-normalization`](openspec/changes/archive/2026-12-08-cache-mixed-csv-normalization/proposal.md) | Быстрее первая строгая нормализация и повторное чтение без полного прохода; bounded revision/format-aware cache, lease, отмена и cleanup; время/RSS/TMP на 5/20 млн. | Закрыт; [замеры](openspec/changes/archive/2026-12-08-cache-mixed-csv-normalization/benchmarks.md), 1151 локальный тест и [CI четырёх платформ](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417) |
| 2 | [`bound-csv-distinct-memory`](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/proposal.md) | Снизить пик памяти фильтра значений и unique для миллионов вариантов, сохранив правки/Unicode/NULL/empty/частоты/отмену; unit tests и замеры 5/20 млн с низкой и высокой кардинальностью. | Закрыт; [14 замеров](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/benchmarks.md), 1196 локальных тестов; [CI точного `156a161`](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467) success на четырёх платформах после повторного ARM job |
| 3 | [`use-stable-macos-qt`](openspec/changes/archive/2026-12-08-use-stable-macos-qt/proposal.md) | Перейти с временного snapshot на проверенный стабильный PySide6 с исправлением Accessibility; source/frozen Cocoa и CI Intel/ARM вместе с Windows/Linux. | Закрыт; [CI `156a161`](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467) success на четырёх платформах, включая source/frozen Cocoa обеих macOS; [проверки и артефакты](openspec/changes/archive/2026-12-08-use-stable-macos-qt/verification.md) |
| 4 | [`accept-csv-value-filter-and-sql`](openspec/changes/archive/2026-12-09-accept-csv-value-filter-and-sql/proposal.md) | Проверить точную автономную Apple Silicon сборку: фильтр значений/правки/отмена, SQL popup/Undo/history/перезапуск; сохранить фактический отчёт. | Закрыт; [ручная приёмка 9 декабря](docs/manual-checks/2026-12-09-arm64-filter-sql.md): фильтр/правки/страницы, SQL popup через кнопку и история на 5 млн; активная отмена отдельно на 20 млн, no-late-result, Retry, навигация и cleanup. Отмена на 5 млн не наблюдалась; popup-геометрия/Ctrl+Space не подтверждены. Исправление [SQL при правках](openspec/changes/archive/2026-12-09-allow-sql-with-unsaved-edits/verification.md) проверено в CI-app `36c93f8`; оба CSV прежние, настройки восстановлены |
| 5 | [`verify-macos-voiceover`](openspec/changes/archive/2026-12-15-verify-macos-voiceover/cancellation.md) | Полный реальный VoiceOver: обычная/закреплённая ячейка, редактор, фильтр, SQL popup и возврат фокуса. | **Отменён пользователем 2026-12-15** и исключён из плана; не возобновляется автоматически. Проверка не выполнялась |
| 6 | [`release-v0-2-0`](openspec/changes/archive/2026-12-09-release-v0-2-0/proposal.md) | После проверок опубликовать v0.2.0 с описанием изменений и автономными пакетами четырёх платформ; обновить README/roadmap. | Закрыт; [v0.2.0 опубликован](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.0), CI `cb1a513` четырёх платформ и все публичные downloads/SHA-256 проверены; [журнал выпуска](docs/releases/v0.2.0-verification.md). VoiceOver не проверен |

Ориентир — [Edit as Table в IntelliJ IDEA](https://www.jetbrains.com/help/idea/editing-csv-and-tsv-files.html) и [редактор данных DataGrip](https://www.jetbrains.com/help/datagrip/data-editor-and-viewer.html). Уже есть редактирование ячеек и диапазонов, операции со строками, Undo/Redo, составная сортировка через Alt, фильтры, выбор видимых столбцов и экспорт CSV/TSV. Для больших файлов сохраняем ограниченный буфер и отменяемые фоновые операции.

| Порядок | OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1. Большие файлы во вкладках | [`large-csv-multitab-performance`](openspec/changes/archive/2026-11-16-large-csv-multitab-performance/proposal.md) | Сортировка и unique не блокируют переключение вкладок. Отмена действует на активные и ожидающие задачи. [Замеры на 5 и 20 млн строк](BENCHMARK.md#v02-сортировка-и-unique-в-двух-вкладках). | Закрыт |
| 2. Переход к строке | [`go-to-csv-row`](openspec/changes/archive/2026-11-18-go-to-csv-row/proposal.md) | Переход по номеру в текущей выборке с фоновой подгрузкой и ограниченным буфером. | Закрыт; проверен тестами |
| 3. Поиск по таблице | [`find-in-csv-view`](openspec/changes/archive/2026-11-18-find-in-csv-view/proposal.md) | Ctrl/⌘+F, подсветка и переход в обе стороны по всей текущей выборке с правками. Отмена оставляет таблицу на месте. | Закрыт; тесты и поиск последней строки на 20 млн |
| 4. Редактор значения | [`edit-csv-cell-value`](openspec/changes/archive/2026-11-18-edit-csv-cell-value/proposal.md) | Shift+Enter открывает многострочный редактор. Подтверждение добавляет одну операцию Undo, Escape отменяет правку, Save и Export сохраняют переносы. | Закрыт; проверен тестами |
| 5. Управление столбцами | [`manage-csv-columns`](openspec/changes/archive/2026-11-18-manage-csv-columns/proposal.md) | Скрытие из заголовка, поиск, восстановление и перетаскивание столбцов. Сессия хранит раскладку; экспорт следует ей, Save сохраняет исходный порядок файла. | Закрыт; проверен тестами |
| 6. Быстрый фильтр из ячейки | [`quick-filter-csv-values`](openspec/changes/archive/2026-11-18-quick-filter-csv-values/proposal.md) | Точное сравнение из контекстного меню, отдельное удаление условий в Selection; один предикат для таблицы, unique и экспорта, включая пустые значения. | Закрыт; проверен тестами |

Базовые функциональные этапы v0.2, проверки и улучшения производительности из плана завершения выше выполнены.

## Фильтр значений столбца — реализован 2026-12-08

| OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- |
| [`filter-csv-column-values`](openspec/changes/archive/2026-12-08-filter-csv-column-values/proposal.md) | Popup в заголовке: поиск, несколько точных значений, отдельные NULL/empty и частоты по всей действующей выборке с правками. Страницы до 200 значений, фон, отмена и защита от устаревших ответов; отметки сохраняются между поисками/страницами. Группы учитываются в unique/экспорте и сохраняются в сессии/recovery. | Закрыт; [проверки и ограничения](openspec/changes/archive/2026-12-08-filter-csv-column-values/verification.md), [замеры 5/20 млн](openspec/changes/archive/2026-12-08-filter-csv-column-values/benchmarks.md) |

Добавлены 120 юнит-тестов; итоговый локальный прогон без единственного нативного Cocoa-теста — **915 passed / 40,64 с**. Локальный нативный повтор не получил фокус окна, но [CI `41056fe`](https://github.com/wa-pis/csv-workbench/actions/runs/48023408464) прошёл все четыре платформы: source и frozen Cocoa на обеих macOS, frozen smoke везде; на момент этого этапа ручная приёмка нового фильтра не выполнялась. Последующая [приёмка фильтра и SQL](docs/manual-checks/2026-12-09-arm64-filter-sql.md) завершена 9 декабря. На 20 млн строк / 8 столбцах с фильтром половины строк расчёт четырёх вариантов занимает 5,61 с / 193 МиБ RSS, 10 млн вариантов — 6,98 с / 1159 МиБ RSS / 251 МиБ временного диска. Активная отмена — 1,73 мс, временные файлы удалены. Удаление лишней сортировки перед GROUP BY снизило пик RAM низкой кардинальности с 698 до 193 МиБ. Последующее снижение памяти для миллионов вариантов описано в завершённом [`bound-csv-distinct-memory`](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/proposal.md).

## SQL-автодополнение и история — закрыт 2026-12-08

| OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- |
| [`complete-csv-sql-queries`](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/proposal.md) | Ctrl+Space и кнопка дополняют SQL по известной схеме без чтения CSV: `csv_data`, ключевые слова и экранированные имена столбцов, до 100 вариантов. Локальная история 50 последних различных попыток Run сохраняется между перезапусками; загрузка, удаление и очистка не выполняют SQL. Прежние фон, отмена и SELECT-only backend сохранены. | Закрыт; 151 новый тест, [проверки](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/verification.md), [стоимость подсказок](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/benchmarks.md) и [CI четырёх платформ](https://github.com/wa-pis/csv-workbench/actions/runs/48027340932) |

Реализация опубликована в `main` коммитом `77e7842`: локально **1066 passed / 38,87 с**, в CI Windows/Linux — 1066 passed и один Cocoa-only skip, на обеих macOS — 1067 passed. Автономные пакеты, frozen smoke и нативные проверки macOS прошли. Подсказки по 4000/40 000 столбцам занимают в медиане 0,089–1,077 мс без чтения CSV. Ручная [приёмка SQL-редактора и фильтра](docs/manual-checks/2026-12-09-arm64-filter-sql.md) завершена 9 декабря; её фактические границы указаны в отчёте. План завершения v0.2 выполнен.

## Этапы редактора — завершены 2026-12-05

Этапы выполнены через OpenSpec с отдельными коммитами и юнит-тестами. Для операций над большими выборками проверены ограниченная память, фоновое выполнение, отмена и замеры ресурсов. Пять основных этапов, утверждённых 5 декабря, и три последующих исправления завершены; завершённые этапы фильтра значений и SQL-редактора описаны выше.

| Порядок | OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1 | `browse-export-sql-results` | Отдельная вкладка SQL-результата; плавная подгрузка всех строк, поиск по результату и атомарный экспорт всего результата в CSV/JSON/Markdown. Один неизменяемый дисковый результат, отмена и ограниченный буфер. | Готово, 2026-12-05 |
| 2 | `virtual-csv-selection` | Диапазоны и целые столбцы за пределами буфера; агрегаты, экспорт и массовые правки используют всё выделение с учётом фильтра, сортировки и правок, одна операция Undo. | Готово, 2026-12-05 |
| 3 | `review-unsaved-csv-changes` | Постраничный просмотр несохранённых правок с исходным/новым значением, переход к ячейке и выборочный откат одной операцией Undo без отмены других правок. | Готово, 2026-12-05 |
| 4 | `editable-csv-record-panel` | Боковая карточка текущей строки: поиск полей, редактирование с общей историей, NULL/empty и переход между строками без потери фокуса/правок. | Готово, 2026-12-05 |
| 5 | `structured-csv-value-editor` | Подсветка, явные проверка и форматирование JSON/XML в многострочном редакторе; подтверждение создаёт один Undo, Escape оставляет исходное значение. | Готово, 2026-12-05 |

### Исправления после ручной проверки — 2026-12-06

| Порядок | OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1 | [`accept-mixed-csv-line-endings`](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/proposal.md) | CSV без заголовка со смешанными CR/LF/CRLF одинаково читается в предпросмотре, схеме и выборке, сохраняя переносы внутри полей, Unicode и NULL/empty. [Замеры 5/20 млн](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/benchmarks.md). | Закрыт; CI четырёх платформ |
| 2 | [`fit-sql-row-number-gutter`](openspec/changes/archive/2026-12-06-fit-sql-row-number-gutter/proposal.md) | Полный номер последней SQL-строки на 5/20 млн помещается в заголовке при прежнем ограниченном буфере, без полного чтения. [Проверки](openspec/changes/archive/2026-12-06-fit-sql-row-number-gutter/verification.md). | Закрыт; CI четырёх платформ |
| 3 | [`close-duckdb-cancel-start-race`](openspec/changes/archive/2026-12-06-close-duckdb-cancel-start-race/proposal.md) | Отмена между последним check и стартом DuckDB не теряется; notifier завершается до закрытия connection, обычный путь не создаёт поток. | Закрыт; CI четырёх платформ |

[CI `cce885d`](https://github.com/wa-pis/csv-workbench/actions/runs/47628928515) подтвердил первые два исправления на всех четырёх платформах: 795 тестов на обеих macOS, 794 и один Cocoa-only skip на Windows/Linux, frozen smoke везде и native Cocoa на macOS. Первый прогон `7f18d59` выявил таймаут старого теста отмены автодополнения на ARM. Гонка исправлена отдельным третьим этапом без увеличения таймаута; [CI `e0a6064`](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797) прошёл все четыре платформы, frozen smoke и native Cocoa.

**[Ручная проверка Apple Silicon `3a07bb1`, 2026-12-07](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md) пройдена:** CSV без заголовка открыл все шесть записей со смешанными CR/LF/CRLF, сохранил точные переносы внутри полей и NULL/empty. На результате из 5 млн строк полный номер `5000000` виден без сокращения, ширина сохраняется после возврата к началу. Автодополнение отменено во время активного поиска по 5 млн строк; растущий временный файл удалён, повторный запрос автодополнения и стрелки работают. SHA-256 источников не изменились. Это GUI-проверка обычного окна на 5 млн строк; точная гонка старта DuckDB покрыта регрессией, отдельного GUI-прогона на 20 млн не было.

**[Повтор точной CI-сборки Apple Silicon `539271b`, 2026-12-07](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-539271b) также пройден:** те же шесть смешанных записей и точные переносы, полный SQL-номер `5000000`, активная отмена автодополнения с очисткой частичного Parquet, повторный поиск и стрелки после отмены. Источники не изменились; границы GUI-проверки остались прежними.

**[Повтор точной CI-сборки Apple Silicon `d170de8`, 2026-12-08](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-d170de8) пройден:** смешанные CR/LF/CRLF и точные переносы внутри шести записей, полный SQL-номер `5000000` при буфере 200 строк, активная отмена автодополнения с удалением растущего Parquet. Повторный поиск и навигация после отмены работают, SHA-256 источников прежние. Проверено обычное окно и CSV на 5 млн строк; границы прежние.

**Проверка переносимости, 2026-12-05:** первая матрица `4d2e81d` прошла Linux и обе архитектуры macOS, включая native Accessibility. Windows обнаружил удержание SQLite-курсоров после отмены и закрытия результата; исправление `close-cancelled-wide-selection-readers` закрывает курсоры до соединения и удаления scratch, без подавления ошибок очистки. Добавлены десять регрессий, включая удержанный traceback; UTF-8 в проверке JSON читается явно. Локально 764 теста прошли (Cocoa проверяется в CI); [повторная матрица `d958039`](https://github.com/wa-pis/csv-workbench/actions/runs/47513134473) прошла Windows, Linux, macOS Intel и Apple Silicon. Время/RAM/диск для больших выборок записаны в отчётах первых двух этапов; после изменения только порядка закрытия курсоров замеры не повторялись.

**Ручная проверка Apple Silicon, 2026-12-05:** [отчёт пяти возможностей](docs/manual-checks/2026-12-05-arm64-workbench-features.md) на CSV с 5 млн строк / 508 МиБ. В CI-сборке проверены SQL-вкладка и полный экспорт, виртуальное выделение и агрегаты, заполнение 1200 строк, обзор и выборочный возврат правок, карточка строки, JSON/XML, отмена SQL/агрегатов/массовой правки/JSON-экспорта и Undo/Redo. Оба полных CSV-экспорта независимо сверены по всем 5 млн записей; исходный CSV не изменился. Найденный сбой видимости цели SQL исправлен этапом [`show-sql-navigation-target`](openspec/changes/archive/2026-12-05-show-sql-navigation-target/proposal.md), добавлена viewport-регрессия. [Матрица исправления `4b5fc5d`](https://github.com/wa-pis/csv-workbench/actions/runs/47517309271) прошла все четыре платформы. **[Ручной повтор новой CI-сборки Apple Silicon, 2026-12-06](docs/manual-checks/2026-12-06-arm64-sql-navigation.md) пройден:** последняя SQL-строка и поиск из конца в начало сразу показывают нужную ячейку; стрелки проходят незагруженные границы 200/201 и 600/601. Непройденные дополнительные варианты и визуальная полировка перечислены в отчётах.

**Другие завершённые возможности:** [`pin-csv-columns`](openspec/changes/archive/2026-11-18-pin-csv-columns/proposal.md) закрыт. Столбцы можно закрепить слева через меню заголовка; настройки сохраняются в сессии.

[`csv-record-view`](openspec/changes/archive/2026-11-18-csv-record-view/proposal.md) закрыт. Карточка показывает видимые поля текущей строки с несохранёнными правками.

[`transpose-csv-range`](openspec/changes/archive/2026-11-18-transpose-csv-range/proposal.md) закрыт. Просмотр транспонированного прямоугольного диапазона до 10 000 ячеек с текущими правками без подгрузки CSV.

[`csv-text-preview`](openspec/changes/archive/2026-11-18-csv-text-preview/proposal.md) закрыт. Переключатель Table/Text показывает первые 128 Ки символов сохранённого файла в выбранной кодировке; чтение фоновое, правки таблицы сохраняются.

[`csv-clipboard-formats`](openspec/changes/archive/2026-11-18-csv-clipboard-formats/proposal.md) закрыт. Copy As поддерживает TSV, CSV, JSON и Markdown с текущими правками; лимиты 10 000 ячеек и 4 МиБ.

[`export-json-markdown`](openspec/changes/archive/2026-11-18-export-json-markdown/proposal.md) закрыт. Потоковый экспорт всей выборки в JSON и Markdown, включая неподгруженные строки и правки; отмена сохраняет прежний файл.

[`compare-csv-by-key`](openspec/changes/archive/2026-11-18-compare-csv-by-key/proposal.md) закрыт. Сравнение сохранённых CSV по уникальному непустому ключу: добавленные, удалённые и изменённые записи, значения до/после, дисковый результат и фоновое чтение страниц. Наборы имён столбцов должны совпадать; порядок может отличаться.

[`recover-unsaved-csv-edits`](openspec/changes/archive/2026-11-18-recover-unsaved-csv-edits/proposal.md) закрыт. Фоновый журнал несохранённых правок отдельно от CSV; предложение восстановления при запуске, проверка ревизии источника, история Undo/Redo и операции со строками. Тестами проверены аварийное завершение процесса, несколько вкладок и ошибки записи.

[`replace-in-csv-view`](openspec/changes/archive/2026-11-20-replace-in-csv-view/proposal.md) закрыт. Поиск и замена первого/всех совпадений во всей текущей выборке с правками: предпросмотр, отмена, проверка устаревшего плана и один шаг Undo/Redo. Предпросмотр ограничен 100 ячейками; применение охватывает все найденные изменения.

[`disk-backed-csv-edits`](openspec/changes/archive/2026-11-20-disk-backed-csv-edits/proposal.md) закрыт. Правки и Undo/Redo на диске, потоковая массовая замена, Parquet для запросов, восстановление без загрузки всех ячеек в RAM. [Замеры на 5 и 20 млн строк](openspec/changes/archive/2026-11-20-disk-backed-csv-edits/benchmarks.md).

Базовые этапы завершены. Четыре этапа полировки взаимодействия с таблицей также завершены (ниже).

Подключения к СУБД, импорт в базу и функции самой IDE вне этого плана.

Исправление фокуса клавиатурного меню ячейки: [`fix-csv-cell-menu-focus`](openspec/changes/archive/2026-11-21-fix-csv-cell-menu-focus/proposal.md) — завершено; 235 тестов прошли.

Диагностика macOS и проверка реального popup: [`diagnose-macos-cell-menu`](openspec/changes/archive/2026-11-21-diagnose-macos-cell-menu/proposal.md) — закрыт; 243 теста прошли. [Ручная приёмка Apple Silicon](openspec/changes/archive/2026-11-21-diagnose-macos-cell-menu/manual-validation.md) CI-сборки `3a52c0c` от 21 ноября 2026 года подтвердила все четыре случая на CSV с 5 млн строк: обычная и закреплённая ячейка, каждая до и во время редактирования. Реальный QMenu подтверждён журналом доставки Down/Enter и Escape.

## Полировка таблицы по сценариям JetBrains

[Сравнение, источники и намеренные отличия](GRID_POLISH.md). Все четыре этапа выполнены через OpenSpec и проверены юнит-тестами.

| Порядок | OpenSpec change | Критерий готовности | Статус |
|---|---|---|---|
| 1 | `polish-csv-keyboard-navigation` | Стрелки, Tab и страницы проходят границы буфера; Go to Row поддерживает column:row | [Завершён](openspec/changes/archive/2026-11-20-polish-csv-keyboard-navigation/proposal.md) |
| 2 | `polish-csv-selection` | Select Row/Column и Extend/Shrink, понятные границы и размер выделения | [Завершён](openspec/changes/archive/2026-11-21-polish-csv-selection/proposal.md) |
| 3 | `polish-csv-cell-editing` | Enter/F2, двойной щелчок, Enter/Escape и один Undo | [Завершён](openspec/changes/archive/2026-11-21-polish-csv-cell-editing/proposal.md) |
| 4 | `polish-csv-context-menus` | Общие действия Edit, корректная цель ПКМ, Menu/Shift+F10 | [Завершён](openspec/changes/archive/2026-11-21-polish-csv-context-menus/proposal.md) |

## Автодополнение значений ячейки

Этап [`complete-csv-cell-values`](openspec/changes/archive/2026-11-21-complete-csv-cell-values/proposal.md) — **закрыт**. Ориентир: [автодополнение значений столбца в DataGrip](https://www.jetbrains.com/help/datagrip/settings-tools-database-data-views.html). Особенно полезно для категорий, статусов и других повторяющихся текстовых значений.

Реализовано и проверено юнит-тестами:

- Команда Complete Value в редакторе обычной и закреплённой ячейки; Ctrl+Space там, где сочетание не перехватывает ОС. Команда доступна из меню независимо от системной раскладки.
- Подсказки по буквальному префиксу из того же столбца всей текущей выборки, включая неподгруженные строки и несохранённые правки. Пустой префикс допустим; повторы исключены, порядок детерминирован, максимум 100 подсказок с указанием ограничения.
- Поиск выполняется в фоне с ограниченной памятью; закрытие редактора, изменение префикса или выборки отменяет/делает устаревшим предыдущий запрос. Результат не попадает в другую ячейку или вкладку.
- Стрелки выбирают подсказку, принятие вставляет её в редактор; только подтверждение ячейки создаёт один Undo. Escape закрывает подсказки без подтверждения правки.
- Юнит-тесты покрывают выборку с фильтром/сортировкой, правки, Unicode, закрепление, отмену и устаревшие ответы. Отдельный замер на 5 и 20 млн строк проверяет время, пик RAM и временный диск при низкой и высокой кардинальности столбца.

[Замеры на 5 и 20 млн строк](openspec/changes/archive/2026-11-21-complete-csv-cell-values/benchmarks.md): на 20 млн category — 3,42 с / 275 МиБ RSS / 0,58 МиБ временного диска; id — 6,66 с / 410 МиБ / 93,5 МиБ. Отмена активного запроса — около 2 мс в этом прогоне.

Агрегаты выделения реализованы этапом `aggregate-csv-selection` (см. ниже). Виртуальное выделение диапазонов за пределами буфера в 600 строк и агрегаты по нему реализованы в [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md). Оба этапа закрыты.

## История v0.1

| Этап | OpenSpec change | Критерий готовности | Статус |
| --- | --- | --- | --- |
| 1. Просмотр | [`open-csv-preview`](openspec/changes/archive/2026-11-14-open-csv-preview/proposal.md) | `uv run csv-workbench` открывает окно; локальный CSV можно открыть и листать без загрузки всей таблицы в GUI. | Закрыт; проверен на macOS |
| 2. Выборка | [`filter-sort-csv`](openspec/changes/archive/2026-11-14-filter-sort-csv/proposal.md) | Визуальный фильтр и сортировка применяются ко всему набору; пользователь может оставить только нужные столбцы. | Закрыт; проверен тестами |
| Просмотр с прокруткой | [`lazy-csv-preview`](openspec/changes/archive/2026-11-14-lazy-csv-preview/proposal.md) | Фоновая догрузка при прокрутке и статистика файла. | Закрыт; проверен тестами |
| 3. Экспорт (v0.1) | [`export-csv-view`](openspec/changes/archive/2026-11-14-export-csv-view/proposal.md) | Все строки текущей выборки экспортируются в отдельный CSV в заданном порядке, включая строки ещё не загруженные в таблицу. Основной сценарий проверен на трёх ОС. | Закрыт; сценарий экспорта прошёл в CI на трёх ОС |
| 4. Большие файлы | [`scale-csv-operations`](openspec/changes/archive/2026-11-14-scale-csv-operations/proposal.md) | Интерфейс реагирует во время тяжёлых операций, их можно отменить; опубликованы замеры времени, RAM и временного диска на небольшом и многогигабайтном CSV. | Закрыт; [замеры на macOS](BENCHMARK.md) |
| 5. Поставка | [`package-desktop-app`](openspec/changes/archive/2026-11-14-package-desktop-app/proposal.md) | Отдельная сборка запускается без установки Python на каждой из трёх ОС. | Закрыт; сборки и проверка бинарника прошли в CI на трёх ОС |

**Поддержка больших CSV в v0.1.0:** [`large-csv-sort-and-distinct`](openspec/changes/archive/2026-11-14-large-csv-sort-and-distinct/proposal.md). Открытие CSV на 5 млн записей, контрольный прогон на 20 млн, сортировка всей выборки и уникальные значения с частотой. Реализованы буфер на 600 строк, дисковый результат сортировки и уникальные значения. [Замеры на 5 и 20 млн](BENCHMARK.md) подтвердили снижение пика RAM после внедрения Polars: сортировка — 941 МиБ, unique по ID — 402 МиБ на широком файле из 20 млн строк.

Условия AND/OR: [`combine-csv-filters`](openspec/changes/archive/2026-11-14-combine-csv-filters/proposal.md) закрыт.

Предпросмотр SQL: [`preview-selection-sql`](openspec/changes/archive/2026-11-14-preview-selection-sql/proposal.md) закрыт.

Редактор SQL: [`query-csv-with-sql`](openspec/changes/archive/2026-11-14-query-csv-with-sql/proposal.md) закрыт.

Сохраняемые сессии: [`save-csv-session`](openspec/changes/archive/2026-11-14-save-csv-session/proposal.md) закрыт.

Цепочки преобразований: [`reusable-csv-transformations`](openspec/changes/archive/2026-11-14-reusable-csv-transformations/proposal.md) закрыт. Обработка данных уже использует DuckDB и Polars. Поддержка дополнительных форматов входных файлов не включена в утверждённый план.

Сохранение CSV и история правок: [`save-and-undo-csv`](openspec/changes/archive/2026-11-15-save-and-undo-csv/proposal.md) закрыт.

Операции с диапазонами и строками: [`edit-csv-ranges-and-rows`](openspec/changes/archive/2026-11-15-edit-csv-ranges-and-rows/proposal.md) закрыт.

Элементы в заголовках и составная сортировка: [`column-header-controls`](openspec/changes/archive/2026-11-15-column-header-controls/proposal.md) закрыт.

Сборка macOS Intel: [`package-macos-intel`](openspec/changes/archive/2026-11-15-package-macos-intel/proposal.md) закрыт; [CI](https://github.com/wa-pis/csv-workbench/actions/runs/43642899420) подтвердил сборки Windows x64, Linux x64, macOS x64 и macOS ARM64.

Настройка формата открытия и предпросмотр CSV/TSV: [`configure-csv-format`](openspec/changes/archive/2026-11-15-configure-csv-format/proposal.md) закрыт.

Ручной выбор кодировки и символа кавычек: [`csv-encoding-and-quote`](openspec/changes/archive/2026-11-15-csv-encoding-and-quote/proposal.md) закрыт.

Настройки формата экспорта CSV/TSV: [`configure-csv-export`](openspec/changes/archive/2026-11-15-configure-csv-export/proposal.md) закрыт.

Пресеты формата открытия и экспорта: [`csv-format-presets`](openspec/changes/archive/2026-11-15-csv-format-presets/proposal.md) закрыт.

Управление пресетами CSV/TSV: [`manage-csv-format-presets`](openspec/changes/archive/2026-11-15-manage-csv-format-presets/proposal.md) закрыт.

Перенос пресетов CSV/TSV через JSON: [`transfer-csv-format-presets`](openspec/changes/archive/2026-11-15-transfer-csv-format-presets/proposal.md) закрыт.

Недавние файлы CSV/TSV: [`recent-csv-files`](openspec/changes/archive/2026-11-15-recent-csv-files/proposal.md) закрыт.

Управление недавними файлами: [`manage-recent-csv-files`](openspec/changes/archive/2026-11-15-manage-recent-csv-files/proposal.md) закрыт.

Открытие CSV/TSV перетаскиванием: [`drop-csv-files`](openspec/changes/archive/2026-11-15-drop-csv-files/proposal.md) закрыт.

Вкладки CSV/TSV: [`tabbed-csv-documents`](openspec/changes/archive/2026-11-16-tabbed-csv-documents/proposal.md) закрыт.

Сохранение и восстановление вкладок: [`workspace-csv-sessions`](openspec/changes/archive/2026-11-16-workspace-csv-sessions/proposal.md) закрыт.

Roadmap задаёт порядок и критерии готовности. Каждый этап начинается с предложения, сценариев, дизайна и списка задач в `openspec/changes/`. После реализации и проверки изменение архивируется, а согласованное поведение попадает в `openspec/specs/`.


Исправление macOS Accessibility: [`fix-macos-table-accessibility`](openspec/changes/archive/2026-11-22-fix-macos-table-accessibility/proposal.md) выполнено. Upstream-дефект Qt воспроизведён до исправления; тогда для macOS закреплён официальный snapshot с Qt 6.12.1. Нативная регрессия включена в автономную сборку; ручная проверка подсказок, правок, Undo и активной отмены на 20 млн строк прошла без падений. Переход на опубликованный стабильный PySide6 6.12.1 закрыт этапом [`use-stable-macos-qt`](openspec/changes/archive/2026-12-08-use-stable-macos-qt/proposal.md); source/frozen Cocoa прошли на Intel и Apple Silicon, полная реальная проверка VoiceOver не выполнялась.

## Проверка значений столбцов

[`validate-csv-cell-values`](openspec/changes/archive/2026-11-22-validate-csv-cell-values/proposal.md) закрыт: типы text/integer/number/date/boolean, nullable, локальная подсветка и объяснение ошибок; правила сохраняются по вкладкам. Фоновая отменяемая проверка всей выборки учитывает скрытые настроенные столбцы, неподгруженные строки и правки. NULL и пустые строки различаются при чтении, редактировании, Undo/Redo, Save и Export. Проверено юнит-тестами. [Ручная проверка автономной сборки Apple Silicon b25a343 от 2026-11-23](openspec/changes/archive/2026-11-22-validate-csv-cell-values/manual-check.md) прошла на 5 млн строк / 182 777 804 байт: типы и подсветка, NULL/empty в основной таблице, полный проход (4 ожидаемые ошибки), активная отмена и восстановление всех правил/nullable из workspace. После восстановления повторный проход дал те же 4 ошибки. Падений и видимого зависания не наблюдалось; новые замеры пика RAM/диска не выполнялись.

[`distinguish-preview-null-empty`](openspec/changes/archive/2026-11-23-distinguish-preview-null-empty/proposal.md) закрыт: найденный при ручной проверке недочёт предпросмотра формата исправлен. Предпросмотр различает NULL и `""` с ручными разделителем, кодировкой и кавычками, включая одноколоночные файлы и переключение настроек. Исправление проверено backend/UI юнит-тестами. [Ручная проверка автономной сборки Apple Silicon 0419d57 от 2026-11-23](openspec/changes/archive/2026-11-23-distinguish-preview-null-empty/manual-check.md) прошла: NULL и пустая строка различаются; смена разделителя `,` ↔ `;` и кавычек `"` ↔ `'` сразу обновляет предпросмотр, включая обратное переключение. Падений не наблюдалось. TSV, другие кодировки и остальные ОС в этом ручном прогоне не проверялись.

## Агрегаты выделения

[`aggregate-csv-selection`](openspec/changes/archive/2026-11-24-aggregate-csv-selection/proposal.md) закрыт: команда в Edit/меню ячейки, нижняя панель count/NULL/empty/numeric/skipped и числовых sum/average/min/max. Расчёт учитывает правки в обычных и закреплённых столбцах, работает в фоне с отменой и сбросом устаревших результатов. Пересечения диапазонов не дублируют ячейки; арифметика sum/average — 38 значащих десятичных цифр. Проверено backend/UI юнит-тестами. Изначально этап охватывал выбранные ячейки текущего буфера; поддержка виртуальных диапазонов всего CSV добавлена в завершённом [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md). Ручной прогон автономной сборки в первоначальный этап не входил.

Ручная проверка агрегатов Apple Silicon `ab1e08f` от 2026-11-24: [отчёт](openspec/changes/archive/2026-11-24-aggregate-csv-selection/manual-check.md). На 5 млн строк подтверждены NULL/empty, числовые агрегаты и несохранённые правки обычных и закреплённых ячеек. Активная отмена вручную не подтверждена: на дополнительной таблице 600 × 2000 запрос macOS Accessibility заблокировал основной поток до запуска агрегатов. Найденный в том прогоне дефект accessibility-обхода и повторная проверка отмены закрыты следующим этапом ниже.


Исправление широкой таблицы macOS: [`bound-macos-csv-accessibility`](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/proposal.md) **закрыт 2026-11-25**. Accessibility ограничен видимой областью, с отдельными ячейками, фокусом, редактором и закреплёнными столбцами. 323 теста прошли, включая реальный Cocoa-обход; автономная сборка Apple Silicon проверена вручную. На 600 × 2000 подтверждены выделение и полный расчёт 1,2 млн ячеек без прежнего зависания; на CSV с числоподобным текстом (242 410 890 байт) Cancel дважды остановил расчёт с сообщением `Selection aggregation cancelled`. Поздний результат не появился, выбор ячейки, прокрутка и новый расчёт работают. [Отчёт и ограничения](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/manual-check.md): macOS использует AXGroup/AXCell вместо AXTable; полный сценарий VoiceOver не проверен. Найденная тогда ошибка открытия 4000 столбцов и последующие операции широкой выборки исправлены отдельными этапами ниже; независимые широкие пути сравнения файлов и SQL позже проверены этапом `scale-wide-csv-sql-and-compare` ниже.

Повторная ручная проверка Apple Silicon из CI для `1223514` от 2026-11-25 **прошла**: на той же таблице 600 × 2000 подтверждены активная отмена 1,2 млн ячеек, отсутствие позднего результата, выбор ячейки и Page Down после отмены; новый расчёт одной ячейки дал Count/Skipped text 1. Артефакт, SHA-256 и препятствия управления окном записаны в [отчёте](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/manual-check.md). [CI](https://github.com/wa-pis/csv-workbench/actions/runs/45484227211) успешно собрал Windows, Linux, macOS Intel и Apple Silicon.

## Потоковый просмотр широких CSV

[`fix-wide-csv-import-memory`](openspec/changes/archive/2026-11-25-fix-wide-csv-import-memory/proposal.md) **закрыт 2026-11-25**: исходный CSV шире 2048 столбцов читается порциями стандартным CSV-парсером; бюджет DuckDB сохранён на 512 MiB. Проверены страницы и переход к концу, отмена, NULL/empty, Unicode, собственные разделитель/кавычки, кодировки, отсутствие заголовка и окончания строк LF/CRLF/CR. Непустая преамбула с иной шириной явно отклоняется вместо показа заголовка как данных.

[Замеры](openspec/changes/archive/2026-11-25-fix-wide-csv-import-memory/benchmarks.md) на 600 × 4000 / 242 422 890 байт: первая страница — 1,47 с / 672 MiB RSS, следующая — 2,00 с / 680 MiB, конец — 3,48 с / 820 MiB; наблюдаемый временный диск — 0–4 байта. 345 тестов прошли, включая нативную регрессию Cocoa. Это проверка backend, без новой автономной сборки и ручной приёмки интерфейса.

### Операции широкой выборки

[`wide-csv-query-performance`](openspec/changes/archive/2026-11-25-wide-csv-query-performance/proposal.md) **закрыт 2026-11-25**: полные значения строк хранятся в SQLite, DuckDB получает только ключи сортировки и идентификаторы. Отфильтрованные широкие представления кешируются на диске и читаются страницами. Правки, добавления и удаления применяются до AND/OR, сортировки и unique; сохранены стабильные идентификаторы, NULL/empty и единая обработка Unicode. Поиск, completion, замена и проверка значений используют этот же путь. Save записывает весь документ в исходном порядке независимо от фильтра; экспорт сохраняет текущую выборку. Проверки отмены, ревизии и атомарная публикация сохранены, обычный CSV-экспорт также отклоняет изменение источника до публикации.

[Замеры](openspec/changes/archive/2026-11-25-wide-csv-query-performance/benchmarks.md) на том же CSV 600 × 4000: сортировка — 3,60 с / 769 MiB RSS, с правкой — 3,46 с / 789 MiB, unique по столбцу с одним значением — 2,62 с / 652 MiB, Save с добавлением строки — 4,09 с / 622 MiB. Подготовка сортировки отменена за 5,5 мс. Бюджет DuckDB остался 512 MiB; наблюдаемый временный диск для сортировки — около 237 MiB, для Save — около 235 MiB без итогового файла. Полный прогон — 398 тестов за 22,69 с, включая нативную регрессию Cocoa; Ruff и строгая валидация OpenSpec прошли. Автономная сборка, ручная приёмка интерфейса и новые замеры на 5/20 млн строк в этот этап не входят.

Независимые пути сравнения файлов и SQL-редактора проверены отдельным этапом `scale-wide-csv-sql-and-compare` ниже. Виртуальное выделение за пределами 600 строк и операции над ним реализованы в [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md); переход на стабильный PySide6 закрыт этапом `use-stable-macos-qt`.

### Ручная приёмка и найденные регрессии — 2026-11-27

[Первоначальная проверка CI-сборки `3aaaa24`](openspec/changes/archive/2026-11-25-wide-csv-query-performance/manual-check.md) подтвердила открытие 600 × 4000, Unicode-фильтр, сортировку, правки в строках 1 и 599, изменение порядка после правки, скрытие столбца, полный Save As и экспорт выборки. Файлы проверены отдельно: Save — 600 × 4000, экспорт — 2 × 3999; исходник не изменён. Тогда приёмку оставили открытой: обнаружились повторное наложение правок на таблицу unique и OOM определения схемы на 6000 × 4000 / 2 469 773 890 байт. Активную отмену на меньшей нагрузке подтвердить не удалось — операция успевала завершиться.

Исправления [`fix-projected-csv-edit-overlay`](openspec/changes/archive/2026-11-27-fix-projected-csv-edit-overlay/proposal.md), [`bound-wide-csv-schema-detection`](openspec/changes/archive/2026-11-27-bound-wide-csv-schema-detection/proposal.md) и [`keep-wide-csv-accessibility-responsive`](openspec/changes/archive/2026-11-27-keep-wide-csv-accessibility-responsive/proposal.md) **закрыты 2026-11-27**. Производные таблицы изолированы от повторного наложения правок CSV; схема и подсчёт широкого файла не требуют полной материализации; Accessibility находит фокус напрямую. 420 тестов за 27,61 с, включая усиленную native-проверку, Ruff и OpenSpec прошли. [CI `1b7832e`](https://github.com/wa-pis/csv-workbench/actions/runs/45897916923) прошёл на Windows, Linux, macOS Intel и Apple Silicon.

[Ручная приёмка точной ARM-сборки `1b7832e`](openspec/changes/archive/2026-11-27-keep-wide-csv-accessibility-responsive/manual-check.md) на CSV **6000 × 4000 / 2,47 ГБ** завершена: Cancel нажат во время активного чтения отдельно для unique и сортировки `n0 DESC`; прежнее представление сохранено. Подтверждены переход к строке 6000 с ожидаемыми значениями и возврат к первой ячейке, отсутствие позднего результата и ограниченный буфер 200–600 строк. Unique учёл контрольную несохранённую правку (`000001: 9`) без ошибочного overlay; Undo/Redo после возврата к CSV прошли, контрольная правка убрана. SHA-256 исходного файла не изменился. Завершившиеся до нажатия попытки не засчитаны как отмена.

В полноэкранном режиме CUA временами терял окно или возвращал прежний кадр; пользователь подтвердил реакцию таблицы на стрелки, а после повторного выбора окна доступ восстановился. Значения навигации проверены свежими Record View/Value Editor. Отдельная приёмка визуальной отрисовки fullscreen, переключение вкладок в этом ручном прогоне, полный VoiceOver и новые замеры на 5/20 млн строк не выполнялись. Независимое исправление Windows-теста прав доступа `3f9d56f` проверено [CI на всех четырёх платформах](https://github.com/wa-pis/csv-workbench/actions/runs/45891799570); код приложения в том коммите не менялся.

### Native-проверка macOS Intel — закрыта 2026-11-27

[`fix-intel-accessibility-smoke-timeout`](openspec/changes/archive/2026-11-27-fix-intel-accessibility-smoke-timeout/proposal.md) **закрыт** после устранения двух 60-секундных таймаутов CI `2cc02d7`. Sample точного Intel-bundle и регрессия со счётчиком подтвердили разворачивание диапазона 400 000 ячеек в `QTableView::selectionChanged`: две панели вызывали `flags` 800 000 раз ради первого индекса. На macOS сохранена базовая перерисовка через `QAbstractItemView` и ограниченные Accessibility-уведомления, добавлены сбрасываемые фазы диагностики и проверки выделения/Paint обеих панелей. Остальные ОС используют прежний обработчик; лимит 60 с и все нативные проверки сохранены.

[CI `db01999`](https://github.com/wa-pis/csv-workbench/actions/runs/45956278622) с первой попытки прошёл на Windows, Linux, macOS Intel и Apple Silicon, включая source и frozen Cocoa smoke на обеих macOS. Локально прошли 425 тестов, Ruff и строгая проверка OpenSpec; обе macOS в CI также выполнили 425 тестов. Frozen Intel дошёл до cleanup за 8,73 с по внутренним фазам (без холодного импорта/запуска процесса), ARM — за 5,59 с; selectAll теперь вызывает 0 `flags`, переход при живом worker — 5. Отмена worker подтверждена. [Отчёт с причиной, метриками и четырьмя артефактами](openspec/changes/archive/2026-11-27-fix-intel-accessibility-smoke-timeout/verification.md) отделяет Rosetta-диагностику от фактической приёмки CI Intel. Новая ручная GUI-приёмка и полный VoiceOver в этот этап не входили.

### SQL и сравнение широких CSV — 2026-11-29

[`scale-wide-csv-sql-and-compare`](openspec/changes/archive/2026-11-29-scale-wide-csv-sql-and-compare/proposal.md) **закрыт** для контрольных агрегаций, сортировки узкой SQL-проекции, широкого предпросмотра и сравнения сохранённых CSV. SQL использует ленивое представление над неизменяемыми Parquet-порциями, точный список разрешённых внутренних файлов и прежний бюджет DuckDB 512 MiB; сохранены один SELECT, CTE, self-join и типы результата. Сравнение хранит строки на диске в SQLite и точно сливает ключи, сохраняя NULL/empty, Unicode, категории и страницы. Порог учитывает удвоенную ширину результата. Оба диалога используют ограниченную Accessibility-иерархию.

[Замеры до/после на 600 × 4000 и 6000 × 4000](openspec/changes/archive/2026-11-29-scale-wide-csv-sql-and-compare/benchmarks.md): прежние SQL и сравнение падали при загрузке. На источнике **2 469 779 891 байт** итоговый SQL занимает **34,29–34,62 с** вместе с подготовкой, пик RSS **748–1299 MiB**, наблюдавшийся временный диск **928 MiB**. Сравнение двух таких файлов — **74,18 с / 438 MiB RSS / 4738 MiB временного диска**. Все 200 × 4000 ячеек SQL-предпросмотра и три полные строки сравнения по 8000 полей проверены. Отмена чтения SQL/compare — **11,6/27,2 мс**, активного SQL/слияния — **23,7/134,4 мс**, включая очистку. Все 16 итоговых cases прошли, временные файлы удалены, SHA-256 входов не изменились. Лимит движка не является пределом RSS всего процесса.

**462 теста прошли за 30,62 с**, включая реальный Cocoa smoke; Ruff, lock-check и строгая валидация OpenSpec прошли. Во время проверки исправлен setup native smoke: выбирается видимая панель редактора и ожидается native keyboard focus перед каждым case; AXTextField, активный worker и лимит 60 с сохранены. Новая сборка, CI и ручная GUI/VoiceOver-приёмка в этот этап не входили.

Обычная SQL-сортировка всех 4000 выходных столбцов (`SELECT * ... ORDER BY`) исправлена следующим этапом ниже. Воспроизведённое тогда отклонение CSV без заголовка со смешанными переводами строк внутри/вне кавычек исправлено в [`accept-mixed-csv-line-endings`](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/proposal.md): строгий временный fallback сохраняет значения и не меняет исходник. [Замеры и оставшаяся стоимость нормализации](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/benchmarks.md) зафиксированы отдельно; [CI `cce885d`](https://github.com/wa-pis/csv-workbench/actions/runs/47628928515) прошёл на четырёх платформах.

### SQL-сортировка тысяч выходных столбцов — 2026-11-30

[`bound-wide-csv-sql-sort`](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/proposal.md) **закрыт**: построчный `SELECT * FROM csv_data [WHERE ...] ORDER BY ... [LIMIT ... OFFSET ...]` сортирует только ключи и стабильные идентификаторы. После закрытия DuckDB значения страницы извлекаются из нужных неизменяемых Parquet-порций; повторного чтения исходного CSV и широкой сортировки payload нет. Сохранены выражения и несколько ключей, NULL/empty, Unicode, пользовательские LIMIT/OFFSET и признак продолжения. Изменения AST выполняет сам DuckDB; сложные SELECT сохраняют прежний backend.

[Замеры](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/benchmarks.md): 600 × 4000 — **3,65 с / 741 MiB RSS / 93 MiB временного диска**; 6000 × 4000 — **31,69 с / 1056 MiB RSS / 928 MiB временного диска**. Все 200 × 4000 ячеек проверены для сортировки и LIMIT/OFFSET на обоих размерах; активная отмена — **4,8/24,6 мс**, очистка полная, SHA исходников неизменны. **538 тестов** и source smoke прошли. [CI 3423d44](https://github.com/wa-pis/csv-workbench/actions/runs/46480651905) зелёный на Windows, Linux, macOS Intel и Apple Silicon; готовые приложения проверяют сортировку 4000 столбцов, обе macOS — native Accessibility. ARM CI переведён на стандартный macOS 26 после отказа GitHub выделить runner macOS 15.

[Ручная проверка Apple Silicon 450ad7d — 2026-12-01](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/manual-check.md) пройдена в автономной сборке из CI 46481869138. На новых CSV 600/6000 × 4000 (247 МБ / 2,47 ГБ) сверены крайние строки SQL-сортировки, последний столбец, NULL/empty и Unicode. Отмена SQL-операции завершилась без позднего результата; после неё работают стрелки и повторная сортировка того же файла, во время SQL переключаются вкладки. SHA-256 источников не изменились. Ручная сверка выборочная; конкретная внутренняя фаза отмены по UI не устанавливается.

Бюджет DuckDB остаётся **512 MiB**, RSS всего процесса измеряется отдельно. Тысячи самих ключей ORDER BY ALL, произвольные проекции, CTE, JOIN, агрегаты и размеры отдельной записи не получают безусловной гарантии ресурсов; расширение оптимизации на эти сценарии не включено в утверждённый план.
