# Apple Silicon 156a161: ручная приёмка фильтра/SQL ожидает окна

**Продолжение 9 декабря:** окно стало доступно, на CSV с 5 млн строк проверены частоты/поиск значений, AND/OR, правка с Undo/Redo, дополнение SQL через кнопку и история с перезапусками. Исходник не изменён, настройки восстановлены. [Частичный отчёт](2026-12-09-arm64-filter-sql.md) сохраняет выполненные действия, обнаруженное отключение SQL при несохранённой правке и оставшиеся пункты; приёмка не закрыта. Ниже — состояние и ограничение именно 8 декабря.

**Не пройдено.** 8 декабря 2026 года новая автономная сборка скачана и запущена, но CUA не смог подключиться к окну: `cgWindowNotFound` ещё до открытия CSV. Проверки фильтра, SQL popup, истории, правок и активной отмены не выполнялись и не считаются успешными. [Чек-лист](2026-12-08-arm64-filter-sql-checklist.md) и OpenSpec остаются открытыми.

## Проверенное происхождение

| Поле | Факт |
| --- | --- |
| Commit | `156a161b29d488cce82ab8c86e9b8df3aeb8ac09` |
| CI | [48087899467, attempt 2](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467), success всех четырёх платформ |
| ARM64 artifact | [16181244296](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/artifacts/16181244296), exact head, `expired=false` |
| API digest внешнего ZIP | `sha256:f7fdecd44ab84053998db5681ec3c282ac4df13b887b319910d943632f8a5fdd` |
| Вложенный архив | `/private/tmp/csv-workbench-manual-156a161/artifact/csv-workbench-Darwin-arm64.zip`, 89 885 490 байт |
| SHA-256 вложенного архива | `5189bb351854ed5ffb952a9489ddfdbc99c92626dd4b376a53c08796e8612e52` |
| App | `/private/tmp/csv-workbench-manual-156a161/extracted/csv-workbench.app` |
| Executable | `Contents/MacOS/csv-workbench`, Mach-O arm64 |
| SHA-256 executable | `e9e6cda21ad99fce81cc9f37dd1609aa0d99ffe58151bfb7cfbd259468afc4d7` |
| Qt framework | `QtCore.framework/Versions/A/Resources/Info.plist`: `CFBundleVersion=6.12.1`, сокращённый `CFBundleShortVersionString=6.12` |

Скачивание выполнено `gh run download`, распаковка — `ditto`, без локальной пересборки. Внешний GitHub ZIP этой командой не сохраняется: его digest взят из API, а не вычислен заново; hashes вложенного архива и executable вычислены локально. [JSON происхождения](assets/2026-12-08/filter-sql/provenance-156a161.json) сохраняет это различие. CI log подтверждает PySide6-Essentials/shiboken6 6.12.1; Python runtime внутри запущенного bundle отдельно не опрашивался.

## Данные и настройки

Подготовлен синтетический CSV `/private/tmp/csv-workbench-manual-156a161/fixtures/filter-sql-5000000.csv`: 5 000 000 записей × 6 столбцов, UTF-8/CRLF, запятая, двойная кавычка, заголовок; 316 250 044 байт. Полный независимый строгий проход подтвердил все значения/ID и точные частоты с bounded memory. SHA-256 — `8e70427d27b26b9aa1bc03fa88a554b0434a203d52704067c7214223eebddf25`. [Манифест](assets/2026-12-08/filter-sql/fixture-manifest.json) и [генератор/verifier](assets/2026-12-08/filter-sql/fixture.py).

До запуска при закрытых прежних тестовых экземплярах экспортирован фактический домен `QSettings("CSV Workbench", "CSV Workbench")`. Private backup находится вне репозитория: `/private/tmp/csv-workbench-manual-156a161/settings-before.plist`, mode 0600; разбор и совпадение app-specific ключей проверены с отключёнными QSettings fallbacks. Доменных ключей — один, SQL history отсутствовала. Remove/Clear history не нажимались; восстановления после тестов ещё не было, поскольку сами тесты не начались. При продолжении сохранить этот backup, после прогона закрыть тестовый app и восстановить домен через `defaults import` с проверкой значений. Не публиковать содержимое backup.

## Ограничение доступа к окну

Два подключения CUA по точному пути app вернули `cgWindowNotFound`. Попытка открыть папку новой сборки через Finder также не дала доступного окна; у Finder был только Desktop. Документированный опциональный `launch_app` в этом runtime отсутствует. Чужие приложения для обхода ограничения не использовались.

Read-only проверка процессов подтвердила запущенный executable новой сборки (PID 12080 на момент проверки). Отчётов `csv-workbench` в доступном каталоге DiagnosticReports не найдено. Это не доказывает отзывчивость таблицы или отсутствие зависания. [Наблюдатель scratch](assets/2026-12-08/filter-sql/observe_scratch.py) остановлен; его [журнал](assets/2026-12-08/filter-sql/unavailable-window-observer.jsonl) видел только два каталога прежних SQL-замеров с JSON, без изменений. Они оставлены на месте; этот журнал не является доказательством отмены или cleanup операции.

Для продолжения требуется открыть именно эту сборку обычным окном macOS и вернуть управление. До этого этап ручной приёмки и публикация v0.2.0 остаются открытыми. VoiceOver отдельно **отложен пользователем**, не включался и не считается проверенным.
