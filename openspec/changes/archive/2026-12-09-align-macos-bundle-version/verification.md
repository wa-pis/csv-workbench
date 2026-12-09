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

## CI и проверка скачанных пакетов 2026-12-09

[Desktop builds 48259384291](https://github.com/wa-pis/csv-workbench/actions/runs/48259384291) завершился `success`, attempt 1, для точного коммита `79ffdaed5a537ec4440accbd17e83f9fd3e636dd`. На всех четырёх платформах шаги pytest, `build_desktop.py` с обязательным frozen smoke и upload прошли. На обеих macOS прошёл source Cocoa test; frozen Cocoa завершил отмену с `busy_native_cancelled=true` и очистку таблицы. В обоих macOS raw logs есть строка `Verified macOS bundle version 0.1.0 and code signature`.

| Платформа | Pytest | CI-артефакт |
| --- | --- | --- |
| Windows x64 | 1205 passed, 1 Cocoa-only skipped / 222,91 с | [16262726622](https://github.com/wa-pis/csv-workbench/actions/runs/48259384291/artifacts/16262726622) |
| Linux x64 | 1205 passed, 1 Cocoa-only skipped / 105,20 с | [16263036131](https://github.com/wa-pis/csv-workbench/actions/runs/48259384291/artifacts/16263036131) |
| macOS Intel | 1206 passed / 351,86 с | [16263455260](https://github.com/wa-pis/csv-workbench/actions/runs/48259384291/artifacts/16263455260) |
| macOS ARM64 | 1206 passed / 145,40 с | [16261444945](https://github.com/wa-pis/csv-workbench/actions/runs/48259384291/artifacts/16261444945) |

API всех четырёх артефактов подтвердил тот же `head_sha` и `expired=false` на момент проверки. Полные artifact ID/digest, test counts, ссылки, локальные пути, hashes и результаты подписи сохранены в [provenance.json](provenance.json). Digest GitHub artifact-контейнера отделён от SHA-256 вложенного платформенного ZIP.

Intel/ARM64 архивы скачаны из этого run в новый `/private/tmp/csv-workbench-packaging-79ffdae`, извлечены через `ditto` без запуска приложений. В обоих готовых plist `CFBundleShortVersionString = CFBundleVersion = 0.1.0`, identifier сохранился `csv-workbench`. `lipo -archs` подтвердил `x86_64` для Intel и `arm64` для ARM64; QtCore/QtGui/QtWidgets имеют ту же архитектуру и версию `6.12.1`. Для обоих пакетов локальный `codesign --verify --deep --strict` завершился с кодом 0, stdout/stderr пусты; байты plist после проверки не изменились. Подпись Intel проверялась статически на ARM64-хосте: это не запуск Intel-приложения.

| Пакет | SHA-256 платформенного ZIP | SHA-256 executable |
| --- | --- | --- |
| Intel | `e8fc7a7ef383a5d6d339b9a87209c66e689fec5c9c6d90b52892f8e35c49f2bd` | `958b7f87a486cb0f559bc24f7c65908574a4a30c2e05eadc644b2f08fcd0ca8f` |
| ARM64 | `eb28b7cd0ba43658c0aba99dd9a61b805d2b2dc434459fdb2caa8d85d445f4d5` | `9aa711c4108e3f9fad9fdb0f33c307c6fca710cf516674c08198cec954bc1492` |

Frozen Cocoa в Intel завершил 2 worker operations, `table-cleanup-end` — через 15,6600 с; ARM64 — 1 operation и 9,2864 с. Эти времена считаются от старта внутренней пробы, а не от холодного запуска приложения и не являются длительностью отмены. На обоих runners установлены PySide6-Essentials/shiboken6 `6.12.1`.

Локальной пересборки, запуска GUI и изменения открытого окна не было. Source CSV и пользовательские настройки этим этапом не затрагивались. Исправление проверено для текущей версии `0.1.0`; будущий bump до `0.2.0` требует своей CI-матрицы. Этап не подтверждает незавершённую ручную приёмку фильтра/SQL или реальный VoiceOver. Задача 2.2 закрыта по фактическим результатам CI и скачанных пакетов; change архивирован 2026-12-09 с обновлением основной спецификации `desktop-distribution`.
