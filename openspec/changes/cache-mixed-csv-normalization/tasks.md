## 1. Реализация

- [x] 1.1 Добавить bounded process-local LRU с lease, revision/format key и дедупликацией concurrent build.
- [x] 1.2 Интегрировать кеш в общий retry/source_read, сохранить проверку источника и независимую отмену.
- [x] 1.3 Ускорить строгий нормализатор без преобразования отдельных значений.

## 2. Проверки

- [x] 2.1 Добавить unit regressions для raw values, malformed, бюджетов/LRU, concurrent readers, cancellation/failure и stale copies.
- [x] 2.2 Повторить время/RSS/TMP на 5/20 млн строк, cold/warm, sort/unique, active cancel и cleanup; сохранить сырые данные и ограничения.
- [x] 2.3 Полный pytest, Ruff, строгий OpenSpec и diff checks.

## 3. Публикация

- [x] 3.1 Обновить roadmap/README, отдельный commit/push main.
- [ ] 3.2 Проверить автономные сборки точного коммита на Windows, Linux, macOS Intel и Apple Silicon.
- [ ] 3.3 Зафиксировать CI, архивировать change и перейти к следующему утверждённому этапу.
