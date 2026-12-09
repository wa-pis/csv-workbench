## Context

Текущий CLI PyInstaller создаёт минимальный macOS `BUNDLE` с версией по умолчанию `0.0.0`. Три метаданных Python-проекта сейчас содержат `0.1.0`; изменение до `0.2.0` относится к отдельному релизному этапу.

## Decisions

Использовать [документированные параметры BUNDLE](https://pyinstaller.org/en/v6.22.3/spec-files.html#spec-file-options-for-a-macos-bundle): `version` задаёт `CFBundleShortVersionString`, `info_plist` добавляет `CFBundleVersion`. Оба значения берутся из `csv_workbench.__version__`, без копии номера релиза в build script. Новый spec применяется только на macOS; Windows/Linux сохраняют текущие CLI-параметры.

Путь entry point задаётся относительно `SPECPATH`, а не рабочей папки. Spec сохраняет windowed/onedir, hidden import `uuid`, текущую обработку зависимостей Analysis и стандартный bundle identifier `csv-workbench`. Новая идентичность, entitlements, signing identity и настройки доступа не вводятся.

В [PyInstaller 6.22.3 BUNDLE](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/PyInstaller/building/osx.py) plist записывается до финального `sign_binary`. После сборки приложение только читается: проверяются обе версии и `codesign --verify --deep --strict`. Несоответствие метаданных или подписи останавливает шаг до запуска существующих frozen/Cocoa smoke и архива. Постобработки plist и повторной подписи нет.

## Validation

Scoped-тесты исполняют настоящий spec с заменой тяжёлых build targets, проверяют источник версии и путь entry point, неизменность plist после проверки, порядок signature/smoke/archive, отказ при неверной/отсутствующей версии или подписи и прежние архивы Windows/Linux. Они не подтверждают настоящий Mach-O build или подпись. Это подтверждает следующая матрица CI на macOS Intel/ARM64; GUI в рамках этого изменения не запускается вручную.

## Risks and Limitations

Текущие стабильные версии `0.1.0`/`0.2.0` совместимы с числовыми версиями Apple. При переходе проекта на prerelease/local PEP 440 версии потребуется отдельное согласование формата Apple. Новый package metadata не заявляет notarization и не подтверждает VoiceOver.
