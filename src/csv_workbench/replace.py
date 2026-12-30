"""Prepare replacements on disk without changing the document."""

import json
from collections import deque
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench import core
from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    editable_query,
    quote_identifier,
    retry_csv_read,
    utf8_source,
)
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.search import SearchMatcher, SearchSpec, cell_batches, scope_indices


def replace_literal(value, needle, replacement, *, first=False):
    with SearchMatcher(SearchSpec(needle), cancel=Cancellation(), replacement=replacement) as matcher:
        return matcher.replacements([value], first=first)[0]


@dataclass
class ReplacementPlan:
    scratch: TemporaryDirectory
    preview: list
    cells: int
    occurrences: int

    def iter_changes(self, *, cancel):
        with (Path(self.scratch.name) / "changes.jsonl").open(encoding="utf-8") as source:
            for line in source:
                cancel.check()
                row, column, before, after = json.loads(line)
                yield ((row, column), before, after)
        cancel.check()

    def prepare(self, edits, *, cancel):
        before = edits.copy() if isinstance(edits, DiskEdits) else DiskEdits()
        if not isinstance(edits, DiskEdits) and edits:
            before = before.updated(edits.items(), cancel=cancel)
        after = before.updated(((key, value) for key, _, value in self.iter_changes(cancel=cancel)), cancel=cancel)
        return DiskBatch(before, after, self.cells)


@contextmanager
def replacement_rows(source, columns, selection, edits, visible, needle, *, cancel, fmt, search=None):
    logical_columns = core.effective_columns(columns, edits)
    if max(len(columns), len(logical_columns)) > core.WIDE_CSV_COLUMNS:
        from csv_workbench.wide import prepare_wide_result

        result = prepare_wide_result(source, columns, selection, edits, cancel=cancel, fmt=fmt)
        with result.scratch, closing(result.iter_rows(cancel=cancel)) as rows:
            yield rows
        return
    with cancel.connection() as connection:
        sql, params = editable_query(
            connection, source, selection, edits, fmt, cancel=cancel, columns=columns,
        )
        position_name = '__csv_replace_position'
        while position_name.casefold() in {name.casefold() for name in logical_columns}:
            position_name += '_'
        identifier = quote_identifier(position_name)
        search = search or SearchSpec(needle)
        scope = scope_indices(visible, search)
        expression = (lambda name: name) if search.match_case else (lambda name: f"lower({name})")
        conditions = "TRUE" if search.regex else ' OR '.join(
            f'contains({expression(quote_identifier(visible[index]))}, {expression("?")})'
            for index in scope
        )
        cursor = connection.execute(
            f'WITH numbered AS (SELECT row_number() OVER () - 1 AS {identifier}, * FROM ({sql})) '
            f'SELECT * FROM numbered WHERE {conditions} ORDER BY {identifier}',
            [*params, *([] if search.regex else [search.text] * len(scope))],
        )

        def rows():
            while batch := cursor.fetchmany(1024):
                cancel.check()
                for position, rid, *values in batch:
                    yield position, rid, values

        with closing(rows()) as stream:
            yield stream


@retry_csv_read
def preview_replacement(path, selection, edits, needle, replacement, *, first=False, fmt=None,
                        cancel=None, search=None):
    cancel = cancel or Cancellation()
    cancel.check()
    search = search or SearchSpec(needle)
    fmt = fmt or CsvFormat()
    scratch = TemporaryDirectory(prefix="csv-replace-")
    preview = []
    cells = occurrences = 0
    try:
        with SearchMatcher(search, cancel=cancel, replacement=replacement) as matcher, \
                utf8_source(path, cancel, fmt) as source:
            physical_columns = core.source_columns(source, cancel, fmt)
            columns = core.effective_columns(physical_columns, edits)
            visible = [name for name in selection.ordered_columns(columns)
                       if selection.visible_columns is None or name in selection.visible_columns]
            indices = {name: column for column, name in enumerate(columns)}
            scope = scope_indices(visible, search)
            with replacement_rows(source, physical_columns, selection, edits, visible, needle,
                                  cancel=cancel, fmt=fmt, search=search) as rows, (
                Path(scratch.name) / "changes.jsonl"
            ).open("w", encoding="utf-8") as output:
                pending = deque()

                def values():
                    for position, row_id, cells in rows:
                        cancel.check()
                        if len(cells) != len(visible):
                            raise ValueError("Replacement view projection changed.")
                        for index in scope:
                            before = cells[index]
                            pending.append((position, row_id, visible[index], before))
                            yield before

                done = False
                for batch in cell_batches(values(), regex=search.regex, cancel=cancel):
                    results = matcher.replacements(batch, first=first)
                    for after, count in results:
                        cancel.check()
                        position, row_id, name, before = pending.popleft()
                        if not count:
                            continue
                        occurrences += count
                        if after != before:
                            output.write(json.dumps(
                                [row_id, indices[name], before, after], ensure_ascii=False,
                            ) + "\n")
                            cells += 1
                            if len(preview) < 100:
                                preview.append((position + 1, name, before, after))
                        if first:
                            done = True
                            break
                    if done:
                        break
        cancel.check()
        return ReplacementPlan(scratch, preview, cells, occurrences)
    except BaseException:
        scratch.cleanup()
        raise
