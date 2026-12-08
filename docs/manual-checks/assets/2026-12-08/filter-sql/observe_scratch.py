"""Observe sizes/cleanup of temporary result files; never drive the application."""

import json
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

base = Path(sys.argv[1])
roots = {Path(tempfile.gettempdir()).resolve(), Path('/private/tmp')}
prefixes = ('csv-result-', 'csv-stage-', 'csv-sql-result-')
previous = {}
started = time.monotonic()
with (base / 'scratch-observer.jsonl').open('w', encoding='utf-8', buffering=1) as log:
    def record(event, **fields):
        log.write(json.dumps({'utc': datetime.now(UTC).isoformat(),
                              'elapsed': time.monotonic() - started,
                              'event': event, **fields}) + '\n')

    record('started', roots=[str(path) for path in sorted(roots)])
    print('Observer ready', flush=True)
    while time.monotonic() - started < 1800 and not (base / 'observer-stop').exists():
        current = {}
        for root in roots:
            for prefix in prefixes:
                for directory in root.glob(prefix + '*'):
                    try:
                        current[str(directory)] = {
                            str(path.relative_to(directory)): path.stat().st_size
                            for path in directory.rglob('*') if path.is_file()
                        }
                    except FileNotFoundError:
                        continue
        for path, files in current.items():
            if previous.get(path) != files:
                record('created' if path not in previous else 'changed', path=path, files=files)
        for path in previous.keys() - current.keys():
            record('removed', path=path, last_files=previous[path])
        previous = current
        time.sleep(0.02)
    record('stopped', remaining=previous)
print('Observer stopped', flush=True)
