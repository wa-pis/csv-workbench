## Why

macOS временно использует официальный PySide snapshot с исправлением QTBUG-149612. Стабильные PySide6-Essentials/shiboken6 6.12.1 опубликованы 1 декабря 2026 года; universal2 wheels сохраняют baseline macOS 14+ и поддерживают Python 3.12. Upstream тег Qt v6.12.1 содержит нужное исправление Accessibility. Пора убрать временный источник пакетов, сохранив регрессии.

## What Changes

- Закрепить оба darwin пакета на стабильном 6.12.1 и убрать direct snapshot URLs.
- Регенерировать uv.lock и проверить источник, hashes, Python/платформенные metadata.
- Повторить unit/native/frozen smoke и автономные сборки всех четырёх платформ.
- Обновить активную документацию; исторические отчёты snapshot оставить неизменными.

## Capabilities

### Modified Capabilities
- `desktop-distribution`: стабильная зависимость macOS с сохранением Accessibility regression.

## Impact

pyproject/lock, README/roadmap и OpenSpec. Runtime и UI логика не меняются. Full VoiceOver и ручная приёмка новой сборки — следующие этапы общего плана, их нельзя засчитать по одному Cocoa smoke.
