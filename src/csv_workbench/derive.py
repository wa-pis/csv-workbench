"""Bounded whole-document recipes and owned materialized column previews."""

import ast
import re
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path
from unicodedata import category

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    effective_columns,
    file_revision,
    read_columns,
    utf8_source,
)
from csv_workbench.edits import DiskEdits
from csv_workbench.schema import DocumentSchema
from csv_workbench.transforms import PreviewValue, TransformBatch, _same_edits
from csv_workbench.validation import PATTERNS
from csv_workbench.wide import effective_rows

MAX_COLUMNS = 16
MAX_LITERAL_BYTES = 65_536
MAX_EXPRESSION_BYTES = 4096
MAX_AST_NODES = 128
MAX_DECIMAL_DIGITS = 1024
MAX_OUTPUT_BYTES = 1_048_576
PREVIEW_LIMIT = 100
_NUMBER = re.compile(PATTERNS['number'])


def _text(value, label, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'{label} must be text within {limit:,} UTF-8 bytes.')
    try:
        valid = len(value.encode('utf-8')) <= limit
    except UnicodeEncodeError:
        valid = False
    if not valid:
        raise ValueError(f'{label} must be text within {limit:,} UTF-8 bytes.')


@dataclass(frozen=True)
class DeriveRecipe:
    operation: str
    columns: tuple[str, ...]
    names: tuple[str, ...]
    separator: str = ''
    expression: str = ''
    scale: int = 6

    def __post_init__(self):
        if self.operation not in ('split', 'combine', 'calculate'):
            raise ValueError('Choose Split, Combine or Calculate.')
        for field in ('columns', 'names'):
            values = getattr(self, field)
            if (not isinstance(values, (tuple, list)) or len(values) > MAX_COLUMNS
                    or any(not isinstance(value, str) or not value for value in values)
                    or len(set(values)) != len(values)):
                raise ValueError('Choose unique input columns and output names.')
            object.__setattr__(self, field, tuple(values))
        if not self.names or any(not name.strip() or any(category(c) == 'Cc' for c in name)
                                 for name in self.names):
            raise ValueError('Enter nonempty output names without control characters.')
        for name in self.names:
            _text(name, 'An output name', MAX_LITERAL_BYTES)
        if len({name.casefold() for name in self.names}) != len(self.names):
            raise ValueError('Output names must be distinct without regard to case.')
        _text(self.separator, 'The literal separator', MAX_LITERAL_BYTES)
        _text(self.expression, 'The expression', MAX_EXPRESSION_BYTES)
        if type(self.scale) is not int or not 0 <= self.scale <= 12:
            raise ValueError('Division decimal places must be between 0 and 12.')
        if self.operation == 'split':
            if len(self.columns) != 1 or not self.separator or self.expression:
                raise ValueError('Split needs one column, a nonempty literal separator and output names.')
        elif self.operation == 'combine':
            if len(self.columns) < 2 or len(self.names) != 1 or self.expression:
                raise ValueError('Combine needs two or more ordered columns and one output name.')
        else:
            if len(self.names) != 1 or not self.expression or self.separator:
                raise ValueError('Calculate needs one output name and an expression.')
            compiled = _Expression(self.expression, self.scale)
            if self.columns and set(self.columns) != set(compiled.columns):
                raise ValueError('Calculate input columns must match the expression references.')


class _Expression:
    def __init__(self, text, scale):
        self.text, self.scale = text, scale
        try:
            tree = ast.parse(text, mode='eval')
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise ValueError('Enter a bounded decimal expression using col("name") and + - * /.') from exc
        if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
            raise ValueError('The expression is too complex.')
        self.columns = []
        self.root = self._compile(tree.body, 0)
        self.columns = tuple(self.columns)
        if len(self.columns) > MAX_COLUMNS:
            raise ValueError('Use at most 16 input columns.')

    def _compile(self, node, depth):
        if depth > 24:
            raise ValueError('The expression is nested too deeply.')
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'col' and len(node.args) == 1 and not node.keywords
                and isinstance(node.args[0], ast.Constant) and type(node.args[0].value) is str
                and node.args[0].value):
            name = node.args[0].value
            if name not in self.columns:
                self.columns.append(name)
            return ('column', name)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literal = ast.get_source_segment(self.text, node)
            if literal is None or _NUMBER.fullmatch(literal) is None:
                raise ValueError('Use ordinary decimal literals without underscores or other bases.')
            return ('literal', _decimal(literal))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return ('positive' if isinstance(node.op, ast.UAdd) else 'negative',
                    self._compile(node.operand, depth + 1))
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            return ({ast.Add: 'add', ast.Sub: 'subtract', ast.Mult: 'multiply', ast.Div: 'divide'}[type(node.op)],
                    self._compile(node.left, depth + 1), self._compile(node.right, depth + 1))
        raise ValueError('Only col("name"), decimal literals, parentheses and + - * / are supported.')

    def evaluate(self, values):
        if any(values[column] is None for column in self.columns):
            return None
        inputs = {column: _decimal(values[column]) for column in self.columns}

        def visit(node):
            kind = node[0]
            if kind == 'literal':
                return node[1]
            if kind == 'column':
                return inputs[node[1]]
            left = visit(node[1])
            if kind in ('positive', 'negative'):
                return left if kind == 'positive' else left.copy_negate()
            right = visit(node[2])
            if kind == 'divide':
                return _divide(left, right, self.scale)
            value = (left + right if kind == 'add' else left - right if kind == 'subtract'
                     else left * right)
            return _bounded(value)

        try:
            with localcontext() as context:
                context.prec = 4096
                context.Emax = 8192
                context.Emin = -8192
                context.traps[Inexact] = True
                value = visit(self.root)
                text = format(value, 'f')
        except DecimalException as exc:
            raise ValueError('The calculation exceeds the exact decimal limits.') from exc
        if value.is_zero():
            return '0'
        return text.rstrip('0').rstrip('.') if '.' in text else text


def _bounded(value):
    if (not value.is_finite() or len(value.as_tuple().digits) > MAX_DECIMAL_DIGITS
            or abs(value.as_tuple().exponent) > MAX_DECIMAL_DIGITS
            or (not value.is_zero() and abs(value.adjusted()) > MAX_DECIMAL_DIGITS)):
        raise ValueError('A decimal value exceeds the 1,024-digit/exponent limit.')
    return value


def _decimal(value):
    if (not isinstance(value, str) or len(value) > 4096
            or _NUMBER.fullmatch(value) is None):
        raise ValueError('A numeric input is empty, invalid or exceeds 4,096 characters.')
    try:
        return _bounded(Decimal(value))
    except DecimalException as exc:
        raise ValueError('A numeric input is invalid.') from exc


def _divide(left, right, scale):
    if right.is_zero():
        raise ValueError('Division by zero.')
    a, b = left.as_integer_ratio()
    c, d = right.as_integer_ratio()
    numerator, denominator = a * d * 10**scale, b * c
    negative = (numerator < 0) != (denominator < 0)
    quotient, remainder = divmod(abs(numerator), abs(denominator))
    twice = 2 * remainder
    if twice > abs(denominator) or (twice == abs(denominator) and quotient % 2):
        quotient += 1
    if negative:
        quotient = -quotient
    return _bounded(Decimal(quotient).scaleb(-scale))


def _generated(recipe, old, expression, inputs):
    if recipe.operation == 'split':
        # A valid result cannot retain more than the per-cell limit in each part.
        retained = MAX_OUTPUT_BYTES * len(recipe.names)
        removed = len(recipe.separator) * (len(recipe.names) - 1)
        if old[0] is not None and len(old[0]) > retained + removed:
            raise ValueError('A generated cell exceeds the 1,048,576-byte UTF-8 limit.')
        pieces = ([None] * len(recipe.names) if old[0] is None else
                  old[0].split(recipe.separator, len(recipe.names) - 1))
        generated = (*pieces, *([None] * (len(recipe.names) - len(pieces))))
    elif recipe.operation == 'combine':
        if None in old:
            return (None,)
        # Reject oversized concatenations before allocating their result.
        size = sum(map(len, old)) + len(recipe.separator) * (len(old) - 1)
        if size > MAX_OUTPUT_BYTES:
            raise ValueError('A generated cell exceeds the 1,048,576-byte UTF-8 limit.')
        size = len(recipe.separator.encode('utf-8')) * (len(old) - 1)
        for value in old:
            size += len(value.encode('utf-8'))
            if size > MAX_OUTPUT_BYTES:
                raise ValueError('A generated cell exceeds the 1,048,576-byte UTF-8 limit.')
        generated = (recipe.separator.join(old),)
    else:
        generated = (expression.evaluate(dict(zip(inputs, old, strict=True))),)
    for value in generated:
        if value is not None:
            _text(value, 'A generated cell', MAX_OUTPUT_BYTES)
    return generated


@dataclass(frozen=True)
class DerivePreview:
    row: int
    rid: int
    inputs: tuple[PreviewValue, ...]
    outputs: tuple[PreviewValue, ...]
    error: str | None = None


class DerivePlan:
    """An owned preview candidate; prepare transfers it to ordinary disk history."""

    def __init__(self, recipe, columns, before, batch, preview, rows, errors, nulls, sources,
                 *, owns_before=False):
        self.recipe, self.columns, self.names = recipe, columns, recipe.names
        self.before, self.batch = before, batch
        self.preview = tuple(preview)
        self.scanned_rows, self.errors, self.nulls = rows, errors, nulls
        self.cells = rows * len(recipe.names)
        self._sources, self._owns_before = sources, owns_before
        self._closed = self._prepared = False

    def prepare(self, edits, *, cancel=None):
        cancel = cancel or Cancellation()
        if self._closed or self._prepared:
            raise ValueError('Prepare a new derivation preview.')
        try:
            _check_sources(self._sources, cancel)
            if not _same_edits(self.before, edits, cancel):
                raise ValueError('The edit snapshot changed. Prepare a new derivation preview.')
            if self.errors:
                raise ValueError(f'Fix {self.errors:,} invalid rows before applying the derivation.')
            if self.batch is None:
                raise ValueError('This derivation candidate is unavailable.')
            cancel.check()
            batch, self.batch = self.batch, None
            self._prepared = True
            return batch
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.batch is not None:
            self.batch.close()
            self.batch = None
        if self._owns_before:
            self.before.store._finalizer()
            self._owns_before = False


def _check_sources(sources, cancel):
    cancel.check()
    try:
        valid = all(file_revision(path) == revision for path, revision in sources)
    except OSError as exc:
        raise ValueError('The source CSV changed. Prepare a new derivation preview.') from exc
    if not valid:
        raise ValueError('The source CSV changed. Prepare a new derivation preview.')


def prepare_derivation(path, edits, recipe, *, fmt=None, cancel=None, document=None):
    """Scan every effective document row and materialize new columns on owned disk."""
    cancel = cancel or Cancellation()
    cancel.check()
    if not isinstance(recipe, DeriveRecipe) or not isinstance(edits, Mapping):
        raise ValueError('Choose a validated derivation recipe and CSV edit snapshot.')  # noqa: TRY004
    path = Path(path).resolve(strict=True)
    document = Path(document or path).resolve(strict=True)
    fmt = fmt or CsvFormat()
    sources = tuple((source, file_revision(source)) for source in dict.fromkeys((path, document)))
    owns_before = not isinstance(edits, DiskEdits)
    before = edits.copy() if not owns_before else DiskEdits()
    owner = batch = None
    try:
        if owns_before and edits:
            before = before.updated(edits.items(), cancel=cancel)
        physical = read_columns(path, fmt=fmt, cancel=cancel)
        columns = effective_columns(physical, before)
        expression = _Expression(recipe.expression, recipe.scale) if recipe.operation == 'calculate' else None
        inputs = tuple(recipe.columns or (expression.columns if expression is not None else ()))
        if missing := set(inputs).difference(columns):
            raise ValueError(f'Unknown input column: {min(missing)}')
        schema = before.schema or DocumentSchema.initial(physical)
        # Validate every output against the complete effective schema first.
        valid = schema
        for name in recipe.names:
            valid = valid.add(name)
        _check_sources(sources, cancel)
        revision = before.store.allocate('revision', schema.revision + 1)
        candidate = schema
        for name in recipe.names:
            identity = before.store.allocate('column', candidate.next_id)
            candidate = candidate.add(name, identity=identity, revision=revision)
        owner = DiskEdits()
        before.store.backup(owner.store.path, lambda: _check_sources(sources, cancel))
        cloned_before = DiskEdits(owner.store, before.versions, before.count, schema=before.schema)
        after = cloned_before.with_schema(candidate, cancel=cancel)
        indices = tuple(columns.index(name) for name in inputs)
        preview = []
        rows = errors = nulls = 0

        def changes():
            nonlocal rows, errors, nulls
            with utf8_source(path, cancel, fmt) as source, closing(
                effective_rows(source, physical, before, cancel=cancel, fmt=fmt)
            ) as records:
                for rid, values in records:
                    cancel.check()
                    rows += 1
                    old = tuple(values[index] for index in indices)
                    error = None
                    try:
                        generated = _generated(recipe, old, expression, inputs)
                    except ValueError as exc:
                        errors += 1
                        error = str(exc)[:1024]
                        generated = (None,) * len(recipe.names)
                    if error is None:
                        nulls += sum(value is None for value in generated)
                    if len(preview) < PREVIEW_LIMIT:
                        preview.append(DerivePreview(rows, rid, tuple(map(PreviewValue.from_value, old)),
                                                     tuple(map(PreviewValue.from_value, generated)), error))
                    elif error is not None and not any(item.error for item in preview):
                        preview[-1] = DerivePreview(rows, rid, tuple(map(PreviewValue.from_value, old)),
                                                   tuple(map(PreviewValue.from_value, generated)), error)
                    if error is None:
                        for index, value in enumerate(generated, len(columns)):
                            if value is not None:
                                yield (rid, index), value
            _check_sources(sources, cancel)
            if not _same_edits(before, edits, cancel):
                raise ValueError('The edit snapshot changed. Prepare a new derivation preview.')

        with closing(changes()) as updates:
            after = after.updated(updates, cancel=cancel,
                                  appended_columns=tuple(column.id for column in candidate.columns[len(columns):]))
        _check_sources(sources, cancel)
        if not _same_edits(before, edits, cancel):
            raise ValueError('The edit snapshot changed. Prepare a new derivation preview.')
        if errors:
            owner.store._finalizer()
            owner = None
        else:
            batch = TransformBatch(cloned_before, after, max(1, rows * len(recipe.names)), before,
                                   owner.store)
            owner = None
        plan = DerivePlan(recipe, inputs, before, batch, preview, rows, errors, nulls, sources,
                          owns_before=owns_before)
        batch = None
        owns_before = False
        return plan
    except BaseException:
        if batch is not None:
            batch.close()
        if owner is not None:
            owner.store._finalizer()
        if owns_before:
            before.store._finalizer()
        raise
