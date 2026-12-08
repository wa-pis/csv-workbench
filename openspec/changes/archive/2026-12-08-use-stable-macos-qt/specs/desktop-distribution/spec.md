## ADDED Requirements

### Requirement: Стабильные Qt зависимости macOS

Проект SHALL использовать совместно закреплённые стабильные PySide6-Essentials и shiboken6 с исправлением QTBUG-149612 вместо временного snapshot. Lock SHALL фиксировать проверяемые registry wheels для macOS Intel и Apple Silicon, сохраняя macOS 14+ и Python 3.12.

#### Scenario: Проверка автономного macOS пакета

- **WHEN** собирается пакет macOS на стабильных зависимостях
- **THEN** source и frozen Accessibility regressions подтверждают фокус, активную отмену и очистку таблиц
- **AND** обе архитектуры macOS, Windows и Linux проходят обязательные tests/build/smoke для точного коммита
- **AND** реальная ручная приёмка и VoiceOver сохраняются отдельными проверками
