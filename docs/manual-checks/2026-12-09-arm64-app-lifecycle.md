# Ручная проверка журнала macOS — Apple Silicon 3728611

## Результат

9 декабря 2026 года выполнены три запуска точной автономной ARM-сборки из CI. Первые два штатно завершены через ⌘Q; третий оставлен открытым. Окно отображается, File открывается и закрывается через Escape. Для каждого процесса создан отдельный журнал с ожидаемыми событиями; оба завершённых PID дополнительно проверены как отсутствующие. Системное сообщение «The application is not open anymore» в этом прогоне не наблюдалось.

## Происхождение сборки

- Commit: `37286117d07cde771ec702503ac446d3a4a5dfc6`.
- [CI 48280957589](https://github.com/wa-pis/csv-workbench/actions/runs/48280957589): success на четырёх платформах.
- [Артефакт 16272620906](https://github.com/wa-pis/csv-workbench/actions/runs/48280957589/artifacts/16272620906): `csv-workbench-macOS-ARM64`, expired=false. SHA-256 скачанного artifact ZIP совпал с GitHub digest: `a108d53da4d80927fca065549804ae6826e5a168d877bddfedaf4b2105be91a5`.
- Вложенный пакет: `csv-workbench-Darwin-arm64.zip`. Его hash, hash executable и исходные artifact metadata сохранены в [provenance.json](assets/2026-12-09/lifecycle-3728611/provenance.json) и [artifact-metadata.json](assets/2026-12-09/lifecycle-3728611/artifact-metadata.json).
- Проверен `Mach-O 64-bit executable arm64`; `codesign --verify --deep --strict` прошёл. Обе версии в Info.plist — `0.2.0`. Эта версия также есть у публичного релиза, поэтому происхождение определяется digest/CI и executable, а не только номером версии.

Приложение распаковано в `/private/tmp/csv-workbench-manual-3728611/extracted/csv-workbench.app`. Путь процесса через ps, `startup.executable` и resolved entrypoint совпали с этой копией во всех трёх запусках. Прежняя пустая копия v0.2.0/PID 33845 предварительно закрыта через ⌘Q; её завершение проверено до запуска новой.

## Запуски и журналы

Время в таблице — Europe/Samara (UTC+4); сами JSONL содержат UTC. До проверки каталога `~/Library/Logs/CSV Workbench/` не было.

| Запуск | PID / run-каталог | Запуск → завершение | Результат |
| --- | --- | --- | --- |
| Первый | 40679 / `run-40679-f2v1tky2` | 14:37:18 → 14:38:07 | Во время работы 4 startup-события; после ⌘Q все 7 событий, PID отсутствует |
| Повторный | 40773 / `run-40773-mivg6hhv` | 14:38:36 → 14:39:10 | Новый PID/каталог; во время работы 4 события, после ⌘Q все 7, PID отсутствует |
| Оставленный открытым | 40859 / `run-40859-3jpes2in` | 14:39:39 → работает на момент финальной проверки | Новый PID/каталог, ровно 4 startup-события, событий выхода пока нет |

Полная последовательность для обоих завершённых запусков:

```text
startup → qt_create_start → qt_create_end → window_shown
→ about_to_quit → main_returned → process_exit
```

У обоих `main_returned.return_code=0`; последний record содержит `phase=atexit`, `return_code=0`, `python_exceptions=0`, `write_failed=false`. Отсутствие процесса независимо подтверждено `os.kill(pid, 0)` → ProcessLookupError. Это не подменяется одним лишь atexit или результатом запроса LaunchServices.

Во всех запусках:

- Один правильный PID на весь файл, валидные JSONL, UTC и неубывающие elapsed/timestamps.
- Startup: `frozen=true`, `mode=normal`, `arch=arm64`, Python `3.12.10`, версия `0.2.0`.
- Qt/PySide `6.12.1`, платформа `cocoa`; `native_fault_capture=true`, `faulthandler_preexisting=false`.
- Run-каталог 0700, events.jsonl и native-fault.log 0600. Все три native-fault.log пустые; Python exception/main_raised events отсутствуют.

После каждого намеренного ⌘Q запрос уже закрытого окна через CUA возвращал `procNotFound`. Это ожидаемый ответ инструмента на обращение к завершённому процессу, а не наблюдение самопроизвольного системного alert. Причина ранее сообщённой пользователем ошибки из этого не выводится.

[Сводка и проверки PID/настроек](assets/2026-12-09/lifecycle-3728611/manual-evidence.json), [живой первый запуск](assets/2026-12-09/lifecycle-3728611/first-live.json), [живой повторный](assets/2026-12-09/lifecycle-3728611/second-live.json), [третий запуск](assets/2026-12-09/lifecycle-3728611/third-live.json). Копии исходных JSONL и пустых native-файлов сохранены в `assets/2026-12-09/lifecycle-3728611/journal-evidence/`; snapshot третьего запуска снят, пока приложение ещё работало.

## Сохранность и границы

CSV не открывались и не изменялись. SHA-256 трёх существующих plist настроек до/после совпали; содержимое настроек в отчёт не копировалось. Автоматизация не менялась.

`process_exit` означает достижение atexit, не атомарное завершение ОС; в двух закрытых случаях проверено и фактическое исчезновение PID. Проверены обычные запуски и ⌘Q, без аварийного завершения приложения. Ручная проверка с CSV/фоновыми задачами, закрытие только окна, Dock/Finder shortcuts, другие ОС и VoiceOver в этот прогон не входят. Прежнее системное сообщение не воспроизведено; его причина остаётся неизвестной.
