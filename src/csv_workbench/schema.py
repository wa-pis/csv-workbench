"""Immutable document columns, independent of physical CSV and view positions."""

from dataclasses import dataclass, replace
from unicodedata import category

MAX_COLUMN_ID = 2**31 - 1
MAX_SCHEMA_REVISION = 2**63 - 1


@dataclass(frozen=True)
class Column:
    id: int
    name: str
    source_index: int | None
    default: str | None = None


@dataclass(frozen=True)
class DocumentSchema:
    base_headers: tuple[str, ...]
    columns: tuple[Column, ...]
    revision: int = 0
    next_id: int = 0

    def __post_init__(self):
        if (not isinstance(self.base_headers, tuple) or not isinstance(self.columns, tuple)
                or not self.base_headers or any(not isinstance(name, str) for name in self.base_headers)
                or len(set(self.base_headers)) != len(self.base_headers)
                or not self.columns or any(not isinstance(column, Column) for column in self.columns)
                or len({column.id for column in self.columns}) != len(self.columns)
                or len({column.name for column in self.columns}) != len(self.columns)
                or type(self.revision) is not int or not 0 <= self.revision < MAX_SCHEMA_REVISION
                or type(self.next_id) is not int or not len(self.base_headers) <= self.next_id <= MAX_COLUMN_ID):
            raise ValueError('Invalid document column schema.')
        for column in self.columns:
            if (not isinstance(column, Column) or type(column.id) is not int
                    or not 0 <= column.id < self.next_id
                    or not isinstance(column.name, str)
                    or (column.source_index is not None and (
                        type(column.source_index) is not int
                        or not 0 <= column.source_index < len(self.base_headers)))
                    or (column.id < len(self.base_headers)
                        and (column.source_index != column.id or column.default is not None))
                    or (column.default is not None and not isinstance(column.default, str))):
                raise ValueError('Invalid document column binding.')
        for index, column in enumerate(self.columns):
            unchanged_original = (column.id < len(self.base_headers)
                                  and column.name == self.base_headers[column.id])
            if not unchanged_original:
                self._name(column.name, excluding=index)

    @classmethod
    def initial(cls, headers):
        names = tuple(headers)
        return cls(names, tuple(Column(index, name, index) for index, name in enumerate(names)),
                   next_id=len(names))

    @property
    def headers(self):
        return [column.name for column in self.columns]

    @property
    def changed(self):
        return (len(self.columns) != len(self.base_headers) or any(
            column != Column(index, name, index)
            for index, (column, name) in enumerate(zip(self.columns, self.base_headers, strict=True))))

    def _index(self, column):
        if type(column) is not int or not 0 <= column < len(self.columns):
            raise ValueError('Choose an existing document column.')
        return column

    def _name(self, name, excluding=None):
        if (not isinstance(name, str) or not name.strip()
                or any(category(character) == 'Cc' for character in name)):
            raise ValueError('Enter a nonempty column name without control characters.')
        if any(index != excluding and column.name.casefold() == name.casefold()
               for index, column in enumerate(self.columns)):
            raise ValueError('A column with this name already exists.')
        return name

    def add(self, name, default=None, *, identity=None, revision=None):
        if default is not None and not isinstance(default, str):
            raise ValueError('A column default must be NULL or text.')
        identity = self.next_id if identity is None else identity
        return replace(self, columns=(*self.columns, Column(identity, self._name(name), None, default)),
                       next_id=max(self.next_id, identity + 1),
                       revision=self.revision + 1 if revision is None else revision)

    def rename(self, column, name, *, revision=None):
        column = self._index(column)
        name = self._name(name, excluding=column)
        if name == self.columns[column].name:
            return self
        columns = list(self.columns)
        columns[column] = replace(columns[column], name=name)
        return replace(self, columns=tuple(columns),
                       revision=self.revision + 1 if revision is None else revision)

    def duplicate(self, column, name, *, identity=None, revision=None):
        column = self.columns[self._index(column)]
        identity = self.next_id if identity is None else identity
        duplicate = replace(column, id=identity, name=self._name(name))
        return replace(self, columns=(*self.columns, duplicate),
                       next_id=max(self.next_id, identity + 1),
                       revision=self.revision + 1 if revision is None else revision)

    def delete(self, column, *, revision=None):
        column = self._index(column)
        if len(self.columns) == 1:
            raise ValueError('Keep at least one document column.')
        return replace(self, columns=self.columns[:column] + self.columns[column + 1:],
                       revision=self.revision + 1 if revision is None else revision)

    def to_dict(self):
        return {'version': 1, 'base_headers': list(self.base_headers), 'revision': self.revision,
                'next_id': self.next_id, 'columns': [
                    {'id': column.id, 'name': column.name, 'source_index': column.source_index,
                     'default': column.default} for column in self.columns]}

    @classmethod
    def from_dict(cls, data):
        if (not isinstance(data, dict) or type(data.get('version')) is not int
                or data['version'] != 1 or not isinstance(data.get('base_headers'), list)
                or not isinstance(data.get('columns'), list)):
            raise ValueError('Invalid document column schema.')
        try:
            columns = tuple(Column(**column) for column in data['columns'])
            return cls(tuple(data['base_headers']), columns, data['revision'], data['next_id'])
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError('Invalid document column schema.') from exc
