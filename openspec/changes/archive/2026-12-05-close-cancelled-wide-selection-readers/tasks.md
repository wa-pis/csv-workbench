## 1. Implementation

- [x] 1.1 Подтвердить Windows failure и воспроизвести незакрытый cursor до cleanup на POSIX с удержанным traceback.
- [x] 1.2 Явно закрывать cursors WideResult page/iter_rows/values до закрытия connection и owned scratch.
- [x] 1.3 Явно закрывать cursor полного SQL snapshot до освобождения reader lease.
- [x] 1.4 Закрывать cursor и генератор изменений при отмене подготовки выборочного Revert.
- [x] 1.5 Указать UTF-8 при чтении Unicode JSON-экспорта в тестах Windows.

## 2. Verification

- [x] 2.1 Проверить реальную отмену aggregate/fill/export широкого диапазона с удержанными native cursor и traceback, закрытием до cleanup и сохранением прежних данных.
- [x] 2.2 Проверить отмену прямых wide page/values и необходимые targeted SQL/review регрессии.
- [x] 2.3 Выполнить полный pytest, Ruff, diff-check и строгую валидацию OpenSpec: 764 passed in 37.77s; проверки прошли.
- [x] 2.4 Записать причину Windows failure, проверенный порядок cleanup и локальные результаты.

## 3. External Verification

Повторная матрица автономных сборок Windows, Linux, macOS Intel и Apple Silicon запускается после коммита исправления. Результаты CI и нативных Cocoa-проверок сообщаются отдельно после завершения матрицы; локальные проверки не подменяют эту проверку.
