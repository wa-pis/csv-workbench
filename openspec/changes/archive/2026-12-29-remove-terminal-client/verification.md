# Проверка remove-terminal-client

**Удаление реализовано и отправлено в main.** Подтверждение полного ARM CI остаётся незавершённым: повторное задание ждёт hosted runner. Архивируется реализация удаления; неподтверждённая задача 2.3 сохранена явно.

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

## Дополнительная локальная ARM-сборка

На том же коде собран локальный Apple Silicon bundle. Проверка версии 0.2.1, подписи и обычный frozen smoke прошли. Полный build завершился ошибкой в native Accessibility smoke: во время редактирования зарегистрированы WindowDeactivate/ApplicationInactive, редактор закрывается и assertion видимого/сфокусированного редактора не проходит. Единственный отдельный повтор на том же binary также завершился потерей фокуса. Независимый diff-review подтвердил неизменность desktop UI, Accessibility, build script и Qt pins; изменена только подсказка в неисполняемой при наличии Qt ветке. Это **не pass** нативного ARM smoke; причина внешней деактивации не установлена. Desktop/runtime logic при удалении TUI не изменялась. CI Intel прошёл обязательный native/frozen smoke; ARM CI остаётся независимой обязательной проверкой.

## CI

Снимок статуса: 2026-12-28T21:03:29+00:00.

Удаление отправлено в `main`: `61b822c1c008523efae2064b5b898052dd278a7d`. [Desktop CI](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/attempts/2) проверяет этот точный SHA. [Машиночитаемая сводка](ci-summary.json).

| Платформа | Тесты | Время pytest | Сборка и smoke |
| --- | --- | --- | --- |
| Linux x64 | 1309 passed, 1 skipped | 108.00 с | [success, архив](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18086511190) |
| Windows x64 | 1308 passed, 2 skipped | 216.66 с | [success, архив](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18086057685) |
| macOS Intel | 1310 passed | 350.98 с | [success, архив](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18084404500) |
| macOS Apple Silicon | ещё не запускались | — | queued, runner и шаги отсутствуют |

Intel прошёл обязательные source/frozen Cocoa проверки, версию bundle и подпись. Граф зависимостей этого SHA тоже success. Первое ARM-задание оставалось без runner/шагов более 20 минут; остановлено и адресно повторено только оно. Три успешных платформы и их артефакты сохранены. Повторный ARM job `162031082506` пока queued; полный CI четырёх платформ не объявляется успешным. Новый публичный релиз и ручная GUI-приёмка не выполнялись.
