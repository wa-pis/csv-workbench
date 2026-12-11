# Проверка стабилизации Preview — 2026-12-12

## Исходное наблюдение

- Commit `8b30e8254f0373cd9666d3dfc95851d9d2327995` менял только документацию и сохранённые результаты ручной проверки.
- [Первая Windows-задача](https://github.com/wa-pis/csv-workbench/actions/runs/48860863083/job/150251082718): `test_replace_preview_full_selection_and_single_undo`, assert `buttons['Replace All'].isEnabled()` после 500 вызовов `QTest.qWait(10)`; **1 failed, 1229 passed, 2 skipped / 174,69 с**. В failure не было текста QLabel или состояния Future.
- [Один повтор того же Windows-кода](https://github.com/wa-pis/csv-workbench/actions/runs/48860863083/job/150261623890): **1230 passed, 2 skipped / 218,19 с**, автономный executable собран и проверен, артефакт загружен. Исходный failure сохраняется в истории CI.
- [Итоговый CI](https://github.com/wa-pis/csv-workbench/actions/runs/48860863083) завершился success на четырёх платформах. Отдельная отмена ARM до выделения runner была инфраструктурной: annotations явно сообщили нехватку hosted macOS arm64 runner; повтор прошёл.

## Установлено и не установлено

Preview выполняет реальный запрос DuckDB и запись дискового плана вне потока UI. Кнопка включается при сборе завершённой задачи таймером Qt. Проверка готовности в старом тесте объединяла backend, доставку события и итоговое состояние кнопки одним пятисекундным бюджетом.

По исходному failure нельзя установить, был ли worker ещё занят или диалог уже обработал backend error. Детерминированный production-дефект не доказан. Поэтому первый шаг — синхронизация реальной интеграции с Future и отдельные управляемые проверки состояния UI, отмены и ошибок. Простое увеличение задержки не считается исправлением.

## Результаты текущего этапа

Изменён только тестовый путь в `tests/test_ui.py`; production-код сохранён. Реальная интеграция получает созданную через MainWindow.submit задачу, ждёт Future с ограниченным бюджетом 10 с, затем один сигнал исходного Qt-таймера через QSignalSpy с прежним пятисекундным guard доставки. Таким образом backend failure/timeout и отсутствие UI-доставки различаются. При ошибке доступны текст QLabel, состояние кнопок, Future, токена и таймера. Это не новый SLA и не увеличение произвольной задержки кнопки.

Сохранены все проверки 1201 строки: фильтр, сортировка, неподгруженные строки, несохранённая правка, содержимое экспорта и ровно одна операция Undo/Redo. Управляемый worker удерживает настоящий готовый дисковый план до явного сигнала; heartbeat Qt подтверждает обработку событий при незавершённой задаче. Отдельно проверены Stop, изменение параметров и закрытие диалога, успешное позднее завершение без применения результата, свежий preview после Stop/reset, применение и Undo. Ошибка OSError отображается в диалоге, не меняет прежние правки/историю и допускает успешный Retry с применением и Undo.

Команды и фактические результаты:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_ui.py -k replace
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py
.venv/bin/ruff check tests/test_ui.py
openspec validate --all --strict
git diff --check
```

- Целевые тесты: **10 passed, 32 deselected / 1,61 с**.
- Полный offscreen-прогон: **1235 passed / 44,89 с**.
- Ruff изменённого Python-файла и whitespace чисты; OpenSpec: **4 passed, 0 failed**.
- Локальный полный прогон не запускает native Cocoa и не меняет фокус пользовательского окна. Обязательные source/frozen Cocoa и лимит 60 с сохраняются в CI обеих macOS.

## CI и завершение

Реализация закоммичена и запушена в main: `0abdb24cf9058157d101d0fb95244ee4726cc9b3`. [CI 48869094939](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939) с первой попытки завершился success на всех четырёх платформах:

| Платформа | pytest | Автономный артефакт |
| --- | --- | --- |
| Windows | 1234 passed, 2 skipped / 215,14 с | [Windows X64](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939/artifacts/16566232970) |
| Linux | 1235 passed, 1 skipped / 101,16 с | [Linux X64](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939/artifacts/16565868196) |
| macOS Intel | 1236 passed / 234,68 с | [macOS X64](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939/artifacts/16567311390) |
| Apple Silicon | 1236 passed / 118,19 с | [macOS ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939/artifacts/16567672142) |

Проверены checkout точного SHA, успешные PyInstaller/frozen smoke/upload и непустые неистёкшие артефакты с тем же head_sha. Обе macOS дополнительно прошли source/frozen Cocoa, версию пакета 0.2.0 и code signature. В каждом frozen Cocoa-журнале завершены 16 native walks, активная отмена worker, очистка fixture и таблицы. [Машиночитаемые результаты и SHA-256 артефактов](ci-verification.json).

Этап закрыт по результатам локальных проверок и CI. Первопричина конкретного старого пятисекундного failure по его логу остаётся неизвестной; новая синхронизация и диагностика делают будущий сбой различимым, не приписывая исправление production, которое не доказано. Новая ручная GUI-приёмка и VoiceOver в этап не входили.
