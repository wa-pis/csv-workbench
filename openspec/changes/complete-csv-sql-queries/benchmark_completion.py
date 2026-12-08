"""Measure metadata-only SQL completion; no CSV or database is opened."""

import json
import platform
import resource
import sys
from statistics import median
from time import perf_counter

from csv_workbench.sql_completion import complete_sql

measurements = []
for count in (4000, 40_000):
    columns = tuple(f'column{i:05}' for i in range(count))
    for query in ('SELECT csv_data.', 'SELECT csv_data.column03'):
        samples = []
        for _ in range(1000):
            started = perf_counter()
            start, end, choices = complete_sql(query, len(query), columns)
            samples.append(perf_counter() - started)
            assert 0 <= start <= end == len(query) and len(choices) == 100
        measurements.append({
            'columns': count, 'query': query, 'calls': len(samples), 'choices': len(choices),
            'median_ms': median(samples) * 1000,
            'p95_ms': sorted(samples)[949] * 1000,
            'rss_high_water_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
                1 if sys.platform == 'darwin' else 1024),
        })
print(json.dumps({'platform': platform.platform(), 'python': platform.python_version(),
                  'measurements': measurements}, ensure_ascii=False, indent=2))
