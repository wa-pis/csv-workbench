# Стабильный Qt — 2026-12-08

## Зависимости и runtime

`uv lock --python 3.12` и `uv sync --locked --python 3.12 --extra dev --extra build` завершены успешно. Darwin-зависимости PySide6-Essentials и shiboken6 заменены совместно с snapshot на registry PyPI **6.12.1**; snapshot URL overrides удалены. Другие зависимости не обновлялись; Windows/Linux остаются на lock-версии 6.12.0. Обе macOS wheels — `cp310-abi3-macosx_14_0_universal2`, то есть сохраняют Python 3.12, macOS 14+, Intel и ARM64.

| Wheel | Размер, байт | SHA-256 в lock |
| --- | ---: | --- |
| PySide6-Essentials | 116204328 | `57145211a3d42fef0e03053e2e95558e9f46e719a7144533b04d50820666c66c` |
| shiboken6 | 498476 | `65674daaf4722d392c7d01859bf26a38e878a7a7d9d49ae2a8eba49ff70df084` |

Фактические `PySide6.__version__`, `shiboken6.__version__` и `QtCore.qVersion()` равны **6.12.1** на Python 3.12.13 / macOS 27.2.1 ARM64. `uv lock --check` успешен. Источники публикации и включение upstream исправления приведены в [design](design.md).

## Локальные проверки

Основной suite на новых зависимостях: **1196 passed in 43.72s**, команда `.venv/bin/pytest -q --ignore=tests/test_macos_accessibility.py -o faulthandler_timeout=45`. Ruff src/tests/performance harnesses и строгий OpenSpec прошли. Новые тесты, зеркалящие номер зависимости, не добавлялись: существующие source/frozen Cocoa regressions проверяют реальное поведение.

Отдельный Cocoa запуск внутри sandbox не увидел экран (`Cannot create window: no screens available`). Повтор с доступом к экрану прошёл legacy/selection/worker setup, но не получил native keyboard focus (`native test window did not become active`), как и ранее в этой локальной среде. Это **не успешная нативная проверка**; обязательные source и frozen Cocoa checks остаются в CI обеих macOS. Тесты, требования к фокусу и timeout не ослаблялись.

## Отдельная ручная приёмка

Фактическая ручная приёмка фильтра/SQL остаётся отдельным обязательным этапом. Настоящий VoiceOver пользователь явно отложил 2026-12-08; он остаётся открытым/отложенным и не получает результат pass. CI ниже не заменяет эти проверки и не означает публикацию v0.2.0.

## Публикация и итоговый CI — 2026-12-08

Коммит **`156a161b29d488cce82ab8c86e9b8df3aeb8ac09`** отправлен в main вместе с отдельным исправлением кодировки Windows-фикстуры `6b646d6`. [Desktop builds 48087899467](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467) завершён **success**, attempt 2, для этого точного head; отдельный Dependency Graph run не является desktop-матрицей.

Первый ARM job `147553316148` был отменён инфраструктурой после ожидания capacity с annotation `no runner acquired`; он не дошёл до проверок приложения. В attempt 2 повторён только ARM job [147565047743](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/job/147565047743). Успешные Windows/Linux/Intel ниже сохранены из первой попытки, а не выполнены повторно. Аналогичная инфраструктурная отмена ARM в предыдущем CI `fe45488` не была runtime-регрессией; реальный Windows fixture fail того CI и его исправление сохранены в [отчёте distinct](../2026-12-08-bound-csv-distinct-memory/verification.md).

| Платформа | Наблюдавшийся результат | Пакет |
| --- | --- | --- |
| Windows x64 | success; 1196 passed, 1 Cocoa-only skipped / 238,48 с; frozen smoke/build/upload successful | [16179972802](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/artifacts/16179972802) |
| Linux x64 | success; 1196 passed, 1 Cocoa-only skipped / 81,13 с; frozen smoke/build/upload successful | [16181211586](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/artifacts/16181211586) |
| macOS Intel | success; 1197 passed / 301,05 с; source Cocoa и frozen Cocoa/build/upload successful | [16180444094](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/artifacts/16180444094) |
| macOS Apple Silicon | success; 1197 passed / 125,52 с; source Cocoa и frozen Cocoa/build/upload successful | [16181244296](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467/artifacts/16181244296) |

Логи обеих macOS подтверждают установку обеих stable зависимостей **6.12.1**. Frozen native smoke сообщил `busy_native_cancelled=true`: Intel — две операции, `table-cleanup-end` за 16,0306 с; ARM — одна операция, cleanup за 6,0883 с. Это внутренние фазы, без запуска процесса. Windows/Linux сохраняют 6.12.0 согласно маркерам lock. Все четыре артефакта проверены по exact head и `expired=false`.

| CI-артефакт | SHA-256 digest artifact-контейнера |
| --- | --- |
| Windows 16179972802 | `1e09306d38d03f98b7c469d1174033d4e5feb793c22b9acdd7cee8a3aee821a3` |
| Linux 16181211586 | `bd2bdab2b9a79eaa443dd17564fc5487188b2964db3f8f7a669415358efb8863` |
| Intel 16180444094 | `175ff09fad6fd3a3870c0f81805de3700f549970036d384a2c16bac04f5c8b9d` |
| ARM 16181244296 | `f7fdecd44ab84053998db5681ec3c282ac4df13b887b319910d943632f8a5fdd` |

Digest внешнего CI-контейнера не является checksum вложенного пользовательского архива и не заменяет будущий релизный `SHA256SUMS`. Этап стабильного Qt закрыт: исходные и автономные native regressions прошли на обеих macOS, tests/build/smoke — на всех четырёх платформах. Локальное ограничение фокуса сохранено в отчёте; ручная приёмка фильтра/SQL, отложенный VoiceOver и публичный релиз этим закрытием не засчитываются.
