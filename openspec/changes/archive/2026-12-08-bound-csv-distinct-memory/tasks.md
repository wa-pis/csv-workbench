## 1. Реализация

- [x] 1.1 Общий disk-partitioned helper для plain/editable/wide distinct и singletons; ingestion без повторного CSV scan.
- [x] 1.2 Исключить повторный ORDER BY в facet pagination с доказанным стабильным порядком.
- [x] 1.3 Unit regressions точных значений/правок/условий, пустого результата, ошибок/отмены и cleanup Windows.

## 2. Проверки

- [x] 2.1 Время/RSS/TMP на 5/20 млн строк: low/high cardinality, полная проверка частот и first/last/search pages.
- [x] 2.2 Отдельно активная отмена ingestion/group/sort с очисткой и неизменным источником.
- [x] 2.3 Полный pytest, Ruff, строгий OpenSpec, diff checks и обновлённые docs.

## 3. Публикация

- [x] 3.1 Commit/push main и CI точного коммита Windows/Linux/macOS Intel/Apple Silicon.
- [x] 3.2 Зафиксировать результаты, архивировать change и продолжить план завершения v0.2.
