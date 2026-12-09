## Локальная проверка 2026-12-09

Исходный дефект обнаружен в неизменённом ARM64-пакете [CI 36c93f8](https://github.com/wa-pis/csv-workbench/actions/runs/48255012411/artifacts/16260688007): `CFBundleShortVersionString` равен `0.0.0`, `CFBundleVersion` отсутствует. Версия Python-проекта на момент исправления — `0.1.0`; изменение до `0.2.0` не входит в этот этап.

Исправление использует [BUNDLE version/info_plist](https://pyinstaller.org/en/v6.22.3/spec-files.html#spec-file-options-for-a-macos-bundle). В [исходнике PyInstaller v6.22.3](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/PyInstaller/building/osx.py) plist формируется и записывается до финальной подписи; дополнительный patch готового приложения не применяется. Build script после сборки читает обе версии и требует успешного `codesign --verify --deep --strict`, затем выполняет прежние frozen/Cocoa smoke и архивирование.

Выполнены только scoped-проверки:

```sh
UV_CACHE_DIR=/private/tmp/csv-workbench-packaging-uv-cache uv run --locked --no-sync --extra dev --extra build pytest -q tests/test_desktop_packaging.py
UV_CACHE_DIR=/private/tmp/csv-workbench-packaging-uv-cache uv run --locked --no-sync --extra dev ruff check scripts/build_desktop.py scripts/csv-workbench-macos.spec tests/test_desktop_packaging.py
openspec validate align-macos-bundle-version --strict --no-interactive
```

Результат: **8 passed / 0,04 с**, Ruff и strict OpenSpec прошли. Тесты исполняют настоящий spec с заменой build targets: проверяют версию из проекта, entry point независимо от cwd, onedir/windowed/uuid, прежний identifier, отсутствие изменения plist, порядок подписи/smoke/архива, остановку при неверных метаданных или подписи и прежние Windows/Linux архивы. Тесты используют доступный установленный build extra; `--no-sync` не обновляет зависимости. В окружении без build extra scoped-модуль пропускается, а CI устанавливает этот extra.

Дополнительно read-only `codesign --verify --deep --strict` завершился с кодом 0 на неизменённой скачанной сборке `36c93f8`. Это подтверждает совместимость строгой команды с текущим пакетом; неправильная версия старого plist сохраняется, а результат не считается проверкой нового spec или новых метаданных.

## Ожидающая проверка

Настоящий пакет с исправлением локально не собирался и GUI не запускался. Открытое окно ручной приёмки не затрагивалось. Следующая CI-матрица точного нового SHA должна подтвердить обе версии и подпись Intel/ARM64, source/frozen Cocoa и четыре автономных пакета. Задача 2.2 остаётся открытой до её результата. Наличие успешного CI старого `36c93f8` не подтверждает это исправление.
