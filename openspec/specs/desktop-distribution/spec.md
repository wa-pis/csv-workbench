# desktop-distribution Specification

## Purpose
Запускать CSV Workbench без отдельно установленного Python.

## Requirements

### Requirement: Автономная сборка
Проект SHALL собираться отдельно на Windows, Linux, macOS Apple Silicon и macOS Intel с включёнными Python, Qt и DuckDB.

#### Scenario: Проверка бинарника
- **WHEN** автономный бинарник запускается на целевой платформе
- **THEN** он инициализирует Qt, открывает CSV через DuckDB и экспортирует выборку

#### Scenario: Выбор пакета macOS
- **WHEN** матрица CI завершает обе сборки macOS
- **THEN** она публикует отдельные артефакты ARM64 и X64

### Requirement: Стабильные Qt зависимости macOS

Проект SHALL использовать совместно закреплённые стабильные PySide6-Essentials и shiboken6 с исправлением QTBUG-149612 вместо временного snapshot. Lock SHALL фиксировать проверяемые registry wheels для macOS Intel и Apple Silicon, сохраняя macOS 14+ и Python 3.12.

#### Scenario: Проверка автономного macOS пакета

- **WHEN** собирается пакет macOS на стабильных зависимостях
- **THEN** source и frozen Accessibility regressions подтверждают фокус, активную отмену и очистку таблиц
- **AND** обе архитектуры macOS, Windows и Linux проходят обязательные tests/build/smoke для точного коммита
- **AND** реальная ручная приёмка и VoiceOver сохраняются отдельными проверками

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
