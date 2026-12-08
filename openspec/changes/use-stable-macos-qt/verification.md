# Стабильный Qt — 2026-12-08

## Зависимости и runtime

`uv lock --python 3.12` и `uv sync --locked --python 3.12 --extra dev --extra build` завершены успешно. Darwin-зависимости PySide6-Essentials и shiboken6 заменены совместно с snapshot на registry PyPI **6.12.1**; snapshot URL overrides удалены. Другие зависимости не обновлялись; Windows/Linux остаются на lock-версии 6.12.0. Обе macOS wheels — `cp310-abi3-macosx_14_0_universal2`, то есть сохраняют Python 3.12, macOS 14+, Intel и ARM64.

| Wheel | Размер, байт | SHA-256 в lock |
| --- | ---: | --- |
| PySide6-Essentials | 116204328 | `57145211a3d42fef0e03053e2e95558e9f46e719a7144533b04d50820666c66c` |
| shiboken6 | 498476 | `65674daaf4722d392c7d01859bf26a38e878a7a7d9d49ae2a8eba49ff70df084` |

Фактические `PySide6.__version__`, `shiboken6.__version__` и `QtCore.qVersion()` равны **6.12.1** на Python 3.12.13 / macOS 27.2.1 ARM64. `uv lock --check` успешен. Источники публикации и включение upstream исправления приведены в [design](design.md).

## Локальные проверки

Основной suite на новых зависимостях: **1196 passed in 43.72s**, команда `.venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py -o faulthandler_timeout=45`. Ruff src/tests/performance harnesses и строгий OpenSpec прошли. Новые тесты, зеркалящие номер зависимости, не добавлялись: существующие source/frozen Cocoa regressions проверяют реальное поведение.

Отдельный Cocoa запуск внутри sandbox не увидел экран (`Cannot create window: no screens available`). Повтор с доступом к экрану прошёл legacy/selection/worker setup, но не получил native keyboard focus (`native test window did not become active`), как и ранее в этой локальной среде. Это **не успешная нативная проверка**; обязательные source и frozen Cocoa checks остаются в CI обеих macOS. Тесты, требования к фокусу и timeout не ослаблялись.

## Следующие проверки

Нужен успешный CI точного опубликованного коммита: tests, frozen smoke и четыре автономных пакета, включая source/frozen Cocoa Intel и ARM. Ручная приёмка фильтра/SQL и настоящий VoiceOver выполняются следующими отдельными этапами, их результат здесь не заявляется.
