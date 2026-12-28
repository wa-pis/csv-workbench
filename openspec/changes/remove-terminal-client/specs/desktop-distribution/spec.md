## ADDED Requirements

### Requirement: Единственный поставляемый интерфейс приложения

Проект SHALL поставлять настольное приложение через команду `csv-workbench`. Исходники и wheel SHALL не содержать терминальный клиент, команду `csv-workbench-tui` или extra `tui`. Runtime и test helpers SHALL не требовать Textual/pywinpty; CI SHALL проверять весь оставшийся desktop/backend набор и автономные сборки четырёх платформ.

#### Scenario: Установка актуального проекта

- **WHEN** пользователь устанавливает проект с desktop extra
- **THEN** единственная команда приложения — `csv-workbench`, открывающая настольный интерфейс
- **AND** wheel не содержит terminal modules и не объявляет TUI-зависимости или extra

#### Scenario: Проверка после удаления TUI

- **WHEN** выполняется CI актуального main
- **THEN** полный оставшийся pytest и автономные Windows/Linux/macOS Intel/ARM64 сборки проходят прежние desktop smoke checks
- **AND** отдельный terminal workflow и терминальные helper scripts отсутствуют
