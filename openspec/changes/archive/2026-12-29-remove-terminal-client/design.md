## Context

TUI был отдельным клиентом общего движка и не является зависимостью desktop. Его удаление не требует отката backend-функций, которые используются настольным приложением.

## Decisions

- Удалить `terminal*.py`, `test_terminal_*.py`, helper scripts, entrypoint, optional extra и отдельный workflow.
- Обновить lock без обновления версий оставшихся зависимостей. Сохранить desktop extra и платформенные Qt pins.
- Desktop CI снова выполняет весь оставшийся pytest; source/frozen/Cocoa проверки сохраняются.
- Очистить актуальную документацию. Исторические результаты сохранить в архиве; история Git не переписывается.
- Сохранить снимок снятой спецификации и удалить все её требования через OpenSpec. `retire_capabilities: true` снимает целую capability из активных specs при архивировании.
- `defer-terminal-open-validation` отменён новым решением, его ожидавшийся CI не засчитывается как успешный. Старые runs остановлены.

## Validation

Полный desktop/backend pytest, Ruff, lock-check, проверка wheel metadata/contents/entrypoints и окружения без TUI, строгая валидация OpenSpec. После push — автономные сборки Windows, Linux и обеих архитектур macOS. Повторные 5/20 млн замеры не требуются: алгоритмы CSV не меняются.
