## Why

Автономная ARM64-сборка `36c93f8` содержит `CFBundleShortVersionString = 0.0.0` и не содержит `CFBundleVersion`, хотя версия Python-проекта — `0.1.0`. Перед выпуском v0.2.0 версия macOS-приложения должна следовать версии текущего исходного дерева. Изменять готовый `Info.plist` после подписи нельзя: это нарушает целостность пакета.

## What Changes

- Собирать macOS через небольшой PyInstaller spec с `BUNDLE(version=__version__, info_plist={"CFBundleVersion": __version__})` до подписи.
- Проверять обе версии готового plist и подпись пакета до smoke checks и архивирования; при несоответствии останавливать сборку.
- Сохранить bundle identifier, hidden import `uuid`, windowed/onedir, обязательные frozen/Cocoa smoke и форматы архивов; пути сборки Windows/Linux не менять.

## Capabilities

### Modified Capabilities

- `desktop-distribution`: согласованные метаданные версии автономного macOS-пакета.

## Impact

`scripts/build_desktop.py`, новый `scripts/csv-workbench-macos.spec`, узкое исключение `.gitignore` и packaging-регрессии. Версия проекта, GUI, зависимости и публикация релиза не меняются. Проверка настоящих пакетов обеих архитектур macOS выполняется в следующей CI-матрице.
