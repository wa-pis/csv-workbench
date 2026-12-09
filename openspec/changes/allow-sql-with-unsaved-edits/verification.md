## Обнаружение и исправление

Во время ручной проверки CI-сборки `156a161` SQL editor оказался недоступен при несохранённой правке; Undo включал кнопку, Redo отключал. Источник найден в `MainWindow.update_status`: кнопка требовала `not self.dirty`, хотя `edit_sql` читает сохранённый путь и прямо сообщает об игнорировании несохранённых правок.

Убрано только условие `not self.dirty`. Блокировки отсутствия файла и активных view/query/save jobs сохранены. Доступность SQL в unique не менялась: этот режим и раньше не входил в условия кнопки SQL editor.

## Автоматические проверки

Новый тест `test_sql_with_unsaved_filtered_edits_reads_saved_source_and_preserves_history` сначала воспроизвёл дефект: после завершения подготовки изменённой отфильтрованной таблицы `dirty=True`, а кнопка отключена. После исправления тест запускает настоящий SQL через кнопку: результат содержит обе сохранённые записи, включая строку за пределами визуального фильтра, с исходным значением изменённой ячейки. Фильтр, порядок столбцов, модель правок и позиции истории не меняются. Undo/Redo после запроса работают, а исходный CSV остаётся побайтово прежним. Во время подготовки таблицы и выполнения запроса кнопка отключена.

Все тесты используют временный CSV, INI QSettings в `tmp_path` и отдельный временный recovery root; пользовательские настройки не затрагиваются.

2026-12-09, macOS Apple Silicon, `QT_QPA_PLATFORM=offscreen`:

- `pytest -q tests/test_sql_query_dialog.py`: **9 passed**, 0.87 s.
- `pytest -q tests/test_sql_query_dialog.py tests/test_sql_editor_ui.py tests/test_sql_results_ui.py tests/test_projection_edits_ui.py tests/test_ui.py`: **90 passed**, 9.96 s.
- `ruff check src/csv_workbench/ui.py tests/test_sql_query_dialog.py`: passed.
- `openspec validate allow-sql-with-unsaved-edits --strict`: valid.

## Оставшаяся проверка

Это проверка исходников, а не исправленного автономного CI-артефакта. Коммит, CI четырёх платформ и ручной повтор сценария в новой Apple Silicon сборке ещё не выполнены. Общий этап приёмки фильтра/SQL и отложенный VoiceOver этим исправлением не закрываются.
