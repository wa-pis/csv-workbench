if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()

import os
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.app_diagnostics import start_diagnostics


def main() -> int:
    from multiprocessing import freeze_support

    freeze_support()
    try:
        if find_spec("PySide6") is None:
            raise ModuleNotFoundError("No module named 'PySide6'", name="PySide6")
    except ModuleNotFoundError as exc:
        if exc.name != "PySide6":
            raise
        print(
            "The desktop client requires the optional 'desktop' dependencies. "
            "Install the same project or wheel with the 'desktop' extra. "
            "In a checkout run: uv run --extra desktop csv-workbench; "
            "or python -m pip install '.[desktop]'.",
            file=sys.stderr,
        )
        return 1
    mode = ('smoke' if sys.argv[1:] == ['--smoke-test'] else
            'accessibility-smoke' if sys.argv[1:] == ['--accessibility-smoke-test'] else 'normal')
    diagnostics = start_diagnostics(mode)
    try:
        code = _run(diagnostics)
    except BaseException as exc:
        if diagnostics is not None:
            diagnostics.record('main_raised', exception_type=type(exc).__name__)
        raise
    if diagnostics is not None:
        diagnostics.main_returned(code)
    return code


def _run(diagnostics) -> int:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import QTimer, qVersion
    from PySide6.QtWidgets import QApplication

    from csv_workbench.core import (
        Cancellation,
        CsvFormat,
        Selection,
        export_csv,
        file_revision,
        prepare_result,
        query_csv,
        read_page,
        write_csv_records,
    )
    from csv_workbench.keyboard_trace import KeyboardTrace
    from csv_workbench.ui import WorkspaceWindow

    smoke = sys.argv[1:] == ["--smoke-test"]
    accessibility = sys.argv[1:] == ["--accessibility-smoke-test"]
    if accessibility:
        from csv_workbench.accessibility_smoke import check_tables, phase
        phase('application-create-start')
    if diagnostics is not None:
        diagnostics.record('qt_create_start', pyside=pyside_version, qt=qVersion())
    app = QApplication([sys.argv[0], "-platform", "offscreen"] if smoke else sys.argv)
    if diagnostics is not None:
        diagnostics.record('qt_create_end', platform=app.platformName())
        app.aboutToQuit.connect(lambda: diagnostics.record('about_to_quit'))
    if accessibility:
        phase('application-create-end')
        return check_tables()
    app.setApplicationName("CSV Workbench")
    if path := os.environ.get("CSV_WORKBENCH_KEY_LOG"):
        try:
            app.keyboard_trace = KeyboardTrace(app, path)
        except OSError as exc:
            print(f"Cannot open keyboard trace: {exc}", file=sys.stderr)
    window = WorkspaceWindow()
    window.resize(1100, 720)
    window.show()
    if diagnostics is not None:
        diagnostics.record('window_shown')
    if smoke:
        from decimal import Decimal

        from csv_workbench.chart_settings import ChartSettings
        from csv_workbench.chart_ui import export_chart_png
        from csv_workbench.charts import chart_csv_view
        from csv_workbench.column_profile import profile_csv_column
        from csv_workbench.core import save_csv
        from csv_workbench.derive import DeriveRecipe, prepare_derivation
        from csv_workbench.display_formats import CellFormat
        from csv_workbench.edits import NEW_ROW, DiskEdits
        from csv_workbench.paste import PasteData, encode_mime, parse_clipboard, preview_paste
        from csv_workbench.search import frozen_smoke
        from csv_workbench.selection_range import VirtualRange
        from csv_workbench.transforms import TransformSpec, preview_transform
        from csv_workbench.transpose_smoke import frozen_smoke as transpose_smoke
        from csv_workbench.ui import PageModel

        frozen_smoke()
        transpose_smoke()
        app.processEvents()
        presentation = PageModel()
        presentation.replace(['amount', 'date'], [('001234.565', '2024-02-29'), (None, '')])
        presentation.display_formats = {
            'amount': CellFormat('number', 2, True),
            'date': CellFormat('date', date_format='DD/MM/YYYY'),
        }
        from PySide6.QtCore import Qt

        if (presentation.index(0, 0).data() != '1,234.56'
                or presentation.index(0, 1).data() != '29/02/2024'
                or presentation.index(0, 0).data(Qt.ItemDataRole.EditRole) != '001234.565'
                or presentation.cell_value(presentation.index(0, 1)) != '2024-02-29'
                or presentation.index(1, 0).data() != 'NULL'
                or presentation.index(1, 1).data() != '""'
                or presentation.edits):
            return 1
        print('Verified display smoke: exact decimals, dates, NULL/empty and unchanged raw values', flush=True)
        with TemporaryDirectory() as scratch:
            source = Path(scratch) / "input.csv"
            target = source.with_name("export.csv")
            label = "Привет, мир! Это проверка русского текста для таблицы"
            source.write_bytes(f'id,label\n001,skip\n002,"{label}"\n'.encode("cp1251"))
            selection = Selection(
                (("label", "ПРИВЕТ"), ("id", "002")), "id", visible_columns=("id",)
            )
            if read_page(source, 0, selection) != (["id"], [("002",)], False):
                return 1
            result = prepare_result(source, selection, distinct="label")
            if result.page(0) != (["Value", "Frequency"], [(label, 1)], False):
                return 1
            if (
                export_csv(source, target, selection) != 1
                or target.read_text(encoding="utf-8") != "id\n002\n"
            ):
                return 1
            chart_source = source.with_name('chart-input.csv')
            chart_source.write_text('group,n,flag\na,1,keep\na,2,drop\nb,3,keep\n,4,keep\n"",5,keep\nb,bad,keep\n', encoding='utf-8')
            chart_bytes = chart_source.read_bytes()
            chart_edits = DiskEdits().updated([((5, 1), '9')], cancel=Cancellation())
            chart_view = Selection(filters=(('flag', 'keep'),), visible_columns=('flag',))
            chart = chart_csv_view(chart_source, chart_view, chart_edits,
                                   ChartSettings(x='group', y='n', aggregate='sum'))
            if (chart.rows, chart.included, chart.nulls, chart.empty) != (5, 3, 1, 1):
                return 1
            if [(point.label, point.value) for point in chart.points] != [('a', 1.0), ('b', 12.0)]:
                return 1
            histogram = chart_csv_view(chart_source, chart_view, chart_edits,
                                       ChartSettings(kind='histogram', x='n', x_type='number'))
            if histogram.included != 5 or sum(point.rows for point in histogram.points) != 5:
                return 1
            chart_png = source.with_name('chart.png')
            export_chart_png(chart_png, chart)
            if (chart_png.read_bytes()[:8] != b'\x89PNG\r\n\x1a\n'
                    or chart_source.read_bytes() != chart_bytes):
                return 1
            print('Verified chart smoke: full-view edits, exclusions, histogram and PNG export', flush=True)
            paste_source = source.with_name("paste.csv")
            original = [("001", "outside", "keep"), ("002", "old", "secret")]
            write_csv_records(["id", "note", "hidden"], original, paste_source,
                              CsvFormat(), Cancellation())
            before_bytes = paste_source.read_bytes()
            edits = DiskEdits()
            clipboard = PasteData((("ёж\nline", "002"), (None, "003")))
            parsed = parse_clipboard("ignored", mime=encode_mime(clipboard))
            plan = preview_paste(
                paste_source,
                Selection(filters=(("id", "002"),), sort_column="id", descending=True,
                          visible_columns=("note", "id")),
                edits, 0, ("note", "id"), parsed, next_row_id=NEW_ROW,
            )
            if plan.target_ids != (1, NEW_ROW) or plan.appended_rows != 1:
                return 1
            try:
                plan.prepare(edits)
            except ValueError as error:
                if "Approve appending" not in str(error):
                    raise
            else:
                return 1
            batch, next_id = plan.prepare(edits, allow_append=True)
            if len(batch) != 3 or next_id != NEW_ROW + 1 or edits:
                return 1
            saved = source.with_name("paste-saved.csv")
            revision = file_revision(paste_source)
            save_csv(paste_source, saved, batch.after, revision)
            if read_page(saved, 0) != (
                ["id", "note", "hidden"],
                [("001", "outside", "keep"), ("002", "ёж\nline", "secret"), ("003", None, None)],
                False,
            ):
                return 1
            save_csv(paste_source, saved, batch.before, revision)
            if read_page(saved, 0) != (["id", "note", "hidden"], original, False):
                return 1
            if paste_source.read_bytes() != before_bytes:
                return 1
            profile = profile_csv_column(
                paste_source, Selection(visible_columns=("id",)), batch.after, "hidden",
                kind="text", nullable=False,
            )
            if (profile.rows, profile.nulls, profile.empty, profile.raw_distinct,
                    profile.invalid, profile.nonempty_invalid) != (3, 1, 0, 2, 1, 0):
                return 1
            if [(item.value.text, item.frequency) for item in profile.top] != [
                ("keep", 1), ("secret", 1), (None, 1),
            ]:
                return 1
            numeric = profile_csv_column(
                paste_source, Selection(filters=(("id", "002"),)), batch.after, "id",
                kind="integer",
            )
            if (numeric.rows != 1 or numeric.total.status != "exact"
                    or Decimal(numeric.total.value) != 2 or numeric.average.status != "exact"
                    or Decimal(numeric.average.value) != 2
                    or sum(item.count for item in numeric.histogram) != 1):
                return 1
            print("Verified column profile smoke: whole-view edits, hidden columns, NULL, "
                  "exact arithmetic, filters and bounded distributions", flush=True)
            plan.close()
            print("Verified clipboard smoke: MIME, whole-view targets, append approval, disk Undo and Save", flush=True)
            renamed = batch.after.schema_change(
                'rename', headers=('id', 'note', 'hidden'), column=1, name='notes Ω',
                cancel=Cancellation(),
            )
            duplicated = renamed.after.schema_change(
                'duplicate', column=1, name='snapshot', cancel=Cancellation(),
            )
            changed = duplicated.after.updated([((1, 1), 'later')], cancel=Cancellation())
            changed = changed.schema_change('delete', column=2, cancel=Cancellation()).after
            changed = changed.schema_change('add', name='new', cancel=Cancellation()).after
            schema_saved = source.with_name('schema-saved.csv')
            save_csv(paste_source, schema_saved, changed, revision)
            if read_page(schema_saved, 0) != (
                ['id', 'notes Ω', 'snapshot', 'new'],
                [('001', 'outside', 'outside', None),
                 ('002', 'later', 'ёж\nline', None), ('003', None, None, None)], False,
            ):
                return 1
            save_csv(paste_source, schema_saved, renamed.before, revision)
            if read_page(schema_saved, 0) != (
                ['id', 'note', 'hidden'],
                [('001', 'outside', 'keep'), ('002', 'ёж\nline', 'secret'), ('003', None, None)], False,
            ) or paste_source.read_bytes() != before_bytes:
                return 1
            print('Verified document column smoke: stable identities, rename, frozen duplicate, '
                  'delete/add, effective rows, Undo and whole-schema Save', flush=True)
            transform_selection = Selection(
                sort_column="id", descending=True, visible_columns=("note", "hidden"),
            )
            transform = preview_transform(
                paste_source, transform_selection, batch.after, ("note",), TransformSpec("upper"),
            )
            try:
                if transform.cells != 2 or transform.scanned_rows != 3:
                    return 1
                uppercase = transform.prepare(batch.after)
            finally:
                transform.close()
            if (len(uppercase) != 2 or uppercase.before.versions != batch.after.versions
                    or len(uppercase.before) != len(batch.after)):
                return 1
            transform = preview_transform(
                paste_source, transform_selection, uppercase.after, ("hidden",),
                TransformSpec("null-to-empty"), span=VirtualRange(0, 0, ("hidden",)),
            )
            try:
                if transform.cells != 1 or transform.scanned_rows != 1:
                    return 1
                null_conversion = transform.prepare(uppercase.after)
            finally:
                transform.close()
            expected_uppercase = [
                ("001", "OUTSIDE", "keep"), ("002", "ЁЖ\nLINE", "secret"), ("003", None, None),
            ]
            expected_converted = [*expected_uppercase[:2], ("003", None, "")]
            for snapshot, expected_rows in (
                (uppercase.before, [
                    ("001", "outside", "keep"), ("002", "ёж\nline", "secret"), ("003", None, None),
                ]),
                (null_conversion.after, expected_converted),
                (null_conversion.before, expected_uppercase),
                (null_conversion.after, expected_converted),
            ):
                save_csv(paste_source, saved, snapshot, revision)
                if read_page(saved, 0) != (["id", "note", "hidden"], expected_rows, False):
                    return 1
            if paste_source.read_bytes() != before_bytes:
                return 1
            null_conversion.close()
            uppercase.close()
            print("Verified transformation smoke: original sorted targets, Unicode edits, "
                  "virtual range, NULL/empty, disk history and whole-document Save", flush=True)
            derive_source = source.with_name('derive.csv')
            derive_headers = ['id', 'code', 'quantity', 'price']
            derive_rows = [('001', 'ёж|', '2', '1.25'), ('002', None, '4', '0.10'),
                           ('003', 'a|b|c', '3', '2')]
            write_csv_records(derive_headers, derive_rows, derive_source, CsvFormat(), Cancellation())
            derive_bytes = derive_source.read_bytes()
            derive_revision = file_revision(derive_source)
            derive_edits = DiskEdits().updated([((2, 1), 'х|у|z')], cancel=Cancellation())
            effective = [*derive_rows[:2], ('003', 'х|у|z', '3', '2')]
            for recipe, outputs in (
                (DeriveRecipe('split', ('code',), ('first', 'rest'), separator='|'),
                 [('ёж', ''), (None, None), ('х', 'у|z')]),
                (DeriveRecipe('combine', ('code', 'id'), ('combined',), separator=':'),
                 [('ёж|:001',), (None,), ('х|у|z:003',)]),
                (DeriveRecipe('calculate', (), ('amount',),
                              expression='col("quantity") * col("price") + 0.1'),
                 [('2.6',), ('0.5',), ('6.1',)]),
            ):
                candidate = prepare_derivation(derive_source, derive_edits, recipe)
                derived = None
                try:
                    if candidate.scanned_rows != 3 or candidate.errors:
                        return 1
                    derived = candidate.prepare(derive_edits)
                    for snapshot, headers, expected in (
                        (derived.after, [*derive_headers, *recipe.names],
                         [(*row, *value) for row, value in zip(effective, outputs, strict=True)]),
                        (derived.before, derive_headers, effective),
                        (derived.after, [*derive_headers, *recipe.names],
                         [(*row, *value) for row, value in zip(effective, outputs, strict=True)]),
                    ):
                        save_csv(derive_source, saved, snapshot, derive_revision)
                        if read_page(saved, 0) != (headers, expected, False):
                            return 1
                finally:
                    candidate.close()
                    if derived is not None:
                        derived.close()
            if derive_source.read_bytes() != derive_bytes:
                return 1
            print('Verified derived-column smoke: split/combine/exact decimals, Unicode, '
                  'NULL/empty, effective edits, disk Undo/Redo and whole-document Save', flush=True)
            from csv_workbench.compare import (
                ColumnPair,
                ComparisonSpec,
                compare_csv,
                export_comparison,
            )

            before = source.with_name('compare-before.csv')
            after = source.with_name('compare-after.csv')
            diff_output = source.with_name('comparison.tsv')
            write_csv_records(
                ['group', 'id', 'amount', 'ignored'],
                [('same', '1', None, 'left'), ('same', '2', 'old', 'left'),
                 ('other', '1', 'gone', 'left')], before, CsvFormat(), Cancellation(),
            )
            write_csv_records(
                ['identifier', 'category', 'total', 'extra'],
                [('1', 'same', '', 'right'), ('2', 'same', 'ёж', 'right'),
                 ('3', 'same', 'new', 'right')], after, CsvFormat(), Cancellation(),
            )
            before_bytes, after_bytes = before.read_bytes(), after.read_bytes()
            specification = ComparisonSpec(
                (ColumnPair('group', 'category'), ColumnPair('id', 'identifier')),
                (ColumnPair('amount', 'total'),), ('ignored',), ('extra',),
            )
            comparison, counts, comparison_page = compare_csv(before, after, spec=specification)
            try:
                expected_rows = [
                    ('Removed', 'other', '1', 'gone', None),
                    ('Changed', 'same', '1', None, ''),
                    ('Changed', 'same', '2', 'old', 'ёж'),
                    ('Added', 'same', '3', None, 'new'),
                ]
                if counts != {'Added': 1, 'Removed': 1, 'Changed': 2}:
                    return 1
                if comparison_page[1:] != (expected_rows, False):
                    return 1
                if comparison.changed_columns(expected_rows[2]) != (3, 4):
                    return 1
                export_format = CsvFormat('\t', True, 'utf-16', "'")
                if export_comparison(comparison, diff_output, output_format=export_format) != 4:
                    return 1
                if read_page(diff_output, 0, fmt=export_format) != (
                    comparison_page[0], expected_rows, False,
                ):
                    return 1
                if (before.read_bytes(), after.read_bytes()) != (before_bytes, after_bytes):
                    return 1
            finally:
                comparison.close()
            print('Verified mapped comparison smoke: composite keys, renamed/ignored fields, '
                  'NULL/empty, complete Unicode TSV export and unchanged inputs', flush=True)
            columns = [f"n{index}" for index in range(4000)]
            rows = [(key, None, "", *(["ёж"] * 3997)) for key in ("a", "b")]
            write_csv_records(columns, rows, source, CsvFormat(), Cancellation())
            if query_csv(source, "SELECT * FROM csv_data ORDER BY n0 DESC") != (
                columns, rows[::-1], False,
            ):
                return 1
        window.close()
        return 0
    QTimer.singleShot(0, window.offer_recovery)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
