## ADDED Requirements

### Requirement: Версия подписанного macOS-пакета

Автономное macOS-приложение SHALL содержать строковые `CFBundleShortVersionString` и `CFBundleVersion`, равные `csv_workbench.__version__` текущего checkout. Оба значения SHALL задаваться через параметры PyInstaller `BUNDLE` до финальной подписи; build process SHALL NOT изменять готовый подписанный plist для исправления версии.

#### Scenario: Сборка версии проекта

- **WHEN** macOS Intel или ARM64 собирается из checkout со стабильной версией проекта
- **THEN** обе версии в готовом `Contents/Info.plist` совпадают с версией проекта
- **AND** существующие bundle identifier, windowed/onedir и hidden import `uuid` сохраняются

#### Scenario: Неверная версия или подпись

- **WHEN** версия отсутствует, отличается от версии проекта или проверка подписи завершается ошибкой
- **THEN** сборка завершается ошибкой до архивирования и загрузки артефакта
- **AND** готовый plist не переписывается для обхода ошибки

#### Scenario: Сохранение обязательных проверок

- **WHEN** версия и подпись macOS-пакета подтверждены
- **THEN** выполняются прежние frozen smoke и нативный Cocoa smoke до создания архива
- **AND** пути сборки, smoke и форматы архивов Windows/Linux не меняются
