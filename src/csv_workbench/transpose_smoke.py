"""Small source/frozen acceptance of both transposed storage paths."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt

from csv_workbench.core import Cancellation, CsvFormat, Selection, write_csv_records
from csv_workbench.edits import DiskEdits
from csv_workbench.transpose import MAX_CELL_CHARS, MAX_FIELDS, MAX_RECORDS, prepare_transpose
from csv_workbench.transpose_ui import TransposeModel


def frozen_smoke():
    with TemporaryDirectory(prefix='csv-transpose-smoke-') as scratch:
        source = Path(scratch) / 'source.csv'
        names = ('id', 'flag', 'note', *(f'f{i}' for i in range(70)))

        def original(rid):
            note = None if rid % 3 == 0 else '' if rid % 3 == 1 else f'Ω-{rid}'
            return (f'{rid:03}', 'keep' if rid % 2 == 0 else 'drop', note,
                    *(('東京' * 3000 if rid == 0 and i == 69 else f'{rid}:{i}')
                      for i in range(70)))

        write_csv_records(names, [original(rid) for rid in range(300)],
                          source, CsvFormat(), Cancellation())
        before = source.read_bytes()
        edits = DiskEdits().updated([((0, 2), 'edited-last-東京'),
                                    ((298, 2), 'edited-first-Ω'), ((4, 1), 'drop')],
                                   cancel=Cancellation())
        fields = ('note', 'id', *(f'f{i}' for i in range(70)))
        view = Selection(filters=(('flag', 'keep'),), sort_column='id', descending=True,
                         visible_columns=fields, column_order=fields)
        identities = [rid for rid in reversed(range(300)) if rid % 2 == 0 and rid != 4]
        result = prepare_transpose(source, view, edits)
        model = TransposeModel()
        try:
            assert result.headers == fields and result.total_rows == len(identities)
            # A prepared window does not depend on reopening the source path.
            moved = source.with_name('saved-source.csv')
            source.rename(moved)
            try:
                for record_offset in (0, 32, 128):
                    for field_offset in (0, 64):
                        window = result.window(record_offset, field_offset)
                        assert window.row_ids == tuple(identities[record_offset:record_offset + MAX_RECORDS])
                        assert window.fields == fields[field_offset:field_offset + MAX_FIELDS]
                        for row, rid in enumerate(window.row_ids):
                            values = dict(zip(names, original(rid), strict=True))
                            if rid in (0, 298):
                                values['note'] = 'edited-last-東京' if rid == 0 else 'edited-first-Ω'
                            for field, name in enumerate(window.fields):
                                expected = values[name]
                                assert window.rows[row][field] == (
                                    expected[:MAX_CELL_CHARS] if expected is not None else None
                                )
                                assert ((row, field) in window.truncated) == (
                                    expected is not None and len(expected) > MAX_CELL_CHARS
                                )
                        model.replace(window)
                        assert model.rowCount() <= MAX_FIELDS and model.columnCount() <= MAX_RECORDS
                        assert model.rowCount() * model.columnCount() <= MAX_FIELDS * MAX_RECORDS
                        assert model.headerData(0, Qt.Orientation.Horizontal) == str(record_offset + 1)
                        assert not model.flags(model.index(0, 0)) & Qt.ItemFlag.ItemIsEditable
            finally:
                moved.rename(source)
            assert source.read_bytes() == before
        finally:
            model.replace()
            result.close()

        wide = Path(scratch) / 'wide.csv'
        headers = [f'w{i}' for i in range(2100)]
        values = [(None, '', *(f'{rid}:Ω:{i}' for i in range(2, 2100))) for rid in range(2)]
        write_csv_records(headers, values, wide, CsvFormat(), Cancellation())
        wide_before = wide.read_bytes()
        result = prepare_transpose(wide, Selection(), DiskEdits())
        try:
            head = result.window(0, 0)
            assert head.rows[0][:2] == (None, '')
            tail = result.window(1, 2080)
            assert tail.fields == tuple(headers[2080:]) and tail.rows == (values[1][2080:],)
            assert wide.read_bytes() == wide_before
        finally:
            result.close()
    print('Verified transpose smoke: full filtered/sorted edited view, both window axes, '
          'unloaded last record, native/wide projection, NULL/empty/Unicode, bounded text/model '
          'and unchanged inputs', flush=True)
