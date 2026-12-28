# Проверка remove-terminal-client

## Объём

По прямому запросу владельца удалены пять модулей TUI, семь терминальных test modules, command/extra `tui`, Textual/pywinpty, два helper scripts и отдельный workflow. Lock очищен от девяти TUI-only dependencies без обновления версий остальных пакетов. README, roadmap и контекст OpenSpec описывают desktop. Общие CSV-алгоритмы не менялись; повторные 5/20 млн замеры не требовались.

`defer-terminal-open-validation` архивирован как отменённый: задача полного CI осталась невыполненной. Прежние macOS jobs не получили hosted runner, повтор остановлен после нового решения владельца. Исторический отчёт не заявляет об успешной матрице.

## Локальные результаты (2026-12-29, Apple Silicon)

- Весь оставшийся desktop/backend pytest: **1310 passed, 52.88 с**, включая нативные macOS-регрессии.
- Desktop entry/packaging contract: 12 passed; проверяет единственный entrypoint, отсутствие TUI extra/dependencies и прежнюю диагностику missing Qt.
- Ruff `check src tests scripts`, `uv lock --check --offline` и `git diff --check`: passed.
- Окончательный wheel собран. Его METADATA и entry_points содержат только `csv-workbench`; terminal modules, extra `tui`, Textual и pywinpty отсутствуют. [Проверка пакета](package-check.json).
- Окружение `.venv` синхронизировано с desktop/dev/build: Textual/Rich и остальная TUI closure удалены, `.venv/bin/csv-workbench-tui` отсутствует. Сгенерированные `build/terminal*`, `dist/terminal` и terminal bytecode удалены.
- Независимый review runtime/packaging/lock/workflow подтвердил сохранение desktop extra и платформенных Qt pins. Desktop workflow выполняет весь оставшийся pytest без устаревших ignores.

## CI

Результат точного коммита удаления будет записан после push и завершения новой desktop-матрицы Windows, Linux, macOS Intel и Apple Silicon. Новый публичный релиз и ручная GUI-приёмка не объявляются выполненными.
