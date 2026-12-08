## Decisions

macOS pins PySide6-Essentials и shiboken6 меняются совместно на 6.12.1. Удаляется весь tool.uv.sources с двумя snapshot URL; uv.lock обновляется штатным uv, без ручной подмены package hashes. Non-mac constraint остаётся прежним; проверяется фактическая разница lock. Universal2/cp310-abi3/macOS14 metadata должна сохранять Intel и ARM64, Python3.12.

Официальные источники: [PySide6-Essentials](https://pypi.org/project/PySide6-Essentials/6.12.1/), [shiboken6](https://pypi.org/project/shiboken6/6.12.1/), [QTBUG-149612](https://qt-project.atlassian.net/browse/QTBUG-149612), [исправление Qt](https://github.com/qt/qtbase/commit/b74d6cb3c5e8418602494ae549b60839d88ef858). Проверка upstream compare подтвердила, что v6.12.1 содержит commit исправления; пакетный metadata не заменяет проверку runtime.

## Validation

Сверить установленный PySide/Qt, выполнить общий unit suite, locked consistency, Ruff/OpenSpec. Проверить source и frozen Cocoa на обеих macOS CI, frozen smoke Windows/Linux и четыре автономных артефакта для точного коммита. Миграция не требует нового runtime unit test, дублирующего строку dependency: реальные packaging/native regressions уже существуют. Старые отчёты с pinned snapshot — фактические исторические записи и не переписываются.
