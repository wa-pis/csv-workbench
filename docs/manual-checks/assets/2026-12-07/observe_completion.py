import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

base = Path('/private/tmp/csv-workbench-manual-3a07bb1')
roots = {Path(tempfile.gettempdir()).resolve(), Path('/private/tmp')}
previous = {}
started = time.monotonic()
with (base / 'completion-observer.jsonl').open('w', buffering=1) as log:
    def record(event, **fields):
        log.write(json.dumps({'utc': datetime.now(timezone.utc).isoformat(),
                              'elapsed': time.monotonic() - started,
                              'event': event, **fields}) + '\n')

    record('started', roots=[str(p) for p in roots])
    print('Observer ready', flush=True)
    while time.monotonic() - started < 1800 and not (base / 'observer-stop').exists():
        current = {}
        for root in roots:
            for directory in root.glob('csv-completion-*'):
                try:
                    files = {str(p.relative_to(directory)): p.stat().st_size
                             for p in directory.rglob('*') if p.is_file()}
                    current[str(directory)] = files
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
