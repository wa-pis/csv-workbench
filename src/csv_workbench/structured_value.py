"""Validate and format one cell without rewriting its scalar values."""

import json
import re
from xml.parsers import expat

MAX_STRUCTURED_CHARS = 1_000_000
MAX_FORMATTED_CHARS = 4_000_000
MAX_DEPTH = 128

_JSON_TOKENS = re.compile(r'"(?:\\.|[^"\\])*"|[{}\[\],:]|[^\s{}\[\],:]+')
_XML_TOKENS = re.compile(
    r'<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>'
    r'|<(?:[^<>"\']|"[^"]*"|\'[^\']*\')+>|[^<]+'
)
_XML_SPACE = 'http://www.w3.org/XML/1998/namespace}space'


def detect_syntax(value):
    text = (value or '').lstrip()
    return 'json' if text.startswith(('{', '[')) else 'xml' if text.startswith('<') else 'text'


def _check_size(text, syntax):
    if syntax not in {'text', 'json', 'xml'}:
        raise ValueError('Choose Text, JSON or XML.')
    if syntax != 'text' and len(text) > MAX_STRUCTURED_CHARS:
        raise ValueError(f'Validation and formatting support up to {MAX_STRUCTURED_CHARS:,} characters.')


def _json(text):
    def reject_constant(value):
        raise ValueError(f'JSON: {value} is not permitted.')

    try:
        json.loads(text, parse_int=str, parse_float=str, parse_constant=reject_constant)
    except json.JSONDecodeError as error:
        raise ValueError(
            f'JSON: {error.msg} (line {error.lineno}, column {error.colno}).'
        ) from None
    except RecursionError:
        raise ValueError(f'JSON nesting must not exceed {MAX_DEPTH} levels.') from None
    depth = 0
    for token in _JSON_TOKENS.finditer(text):
        value = token.group()
        if value in ('{', '['):
            depth += 1
            if depth > MAX_DEPTH:
                raise ValueError(f'JSON nesting must not exceed {MAX_DEPTH} levels.')
        elif value in ('}', ']'):
            depth -= 1


def _xml(text):
    nodes, stack = [], []
    parser = expat.ParserCreate(namespace_separator='}')

    def start(_name, attributes):
        if len(stack) >= MAX_DEPTH:
            raise ValueError(f'XML nesting must not exceed {MAX_DEPTH} levels.')
        preserve = stack[-1]['preserve'] if stack else False
        if attributes.get(_XML_SPACE) in {'default', 'preserve'}:
            preserve = attributes[_XML_SPACE] == 'preserve'
        node = {'preserve': preserve, 'text': False, 'child': False}
        if stack:
            stack[-1]['child'] = True
        nodes.append(node)
        stack.append(node)

    def character_data(data):
        if stack and data:
            stack[-1]['text'] = True

    def child(*_):
        if stack:
            stack[-1]['child'] = True

    def cdata():
        if stack:
            stack[-1]['text'] = True

    def reject_declaration(*_):
        raise ValueError('XML: DTD and entity declarations are not permitted.')

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _: stack.pop()
    parser.CharacterDataHandler = character_data
    parser.CommentHandler = child
    parser.ProcessingInstructionHandler = child
    parser.StartCdataSectionHandler = cdata
    parser.StartDoctypeDeclHandler = reject_declaration
    parser.EntityDeclHandler = reject_declaration
    parser.ExternalEntityRefHandler = reject_declaration
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        parser.Parse(text, True)
    except expat.ExpatError as error:
        raise ValueError(
            f'XML: {expat.ErrorString(error.code)} '
            f'(line {error.lineno}, column {error.offset + 1}).'
        ) from None
    return nodes


def validate_structured(text, syntax):
    _check_size(text, syntax)
    if syntax == 'json':
        _json(text)
    elif syntax == 'xml':
        _xml(text)


def _format_json(text, write):
    tokens = (match.group() for match in _JSON_TOKENS.finditer(text))
    token = next(tokens, None)
    previous, depth = None, 0
    while token is not None:
        following = next(tokens, None)
        if token in ('{', '['):
            write(token)
            depth += 1
            if following not in ('}', ']'):
                write('\n' + '  ' * depth)
        elif token in ('}', ']'):
            depth -= 1
            if previous not in ('{', '['):
                write('\n' + '  ' * depth)
            write(token)
        elif token == ',':
            write(',\n' + '  ' * depth)
        elif token == ':':
            write(': ')
        else:
            write(token)
        previous, token = token, following


def _format_xml(text, nodes, write):
    elements, stack = iter(nodes), []
    for match in _XML_TOKENS.finditer(text):
        token = match.group()
        if token.startswith('</'):
            node = stack.pop()
            if node['child'] and not node['text'] and not node['preserve']:
                write('\n' + '  ' * len(stack))
        elif token.startswith('<'):
            if stack and stack[-1]['child'] and not stack[-1]['text'] and not stack[-1]['preserve']:
                write('\n' + '  ' * len(stack))
            if not token.startswith(('<?', '<!')):
                node = next(elements)
                if not token.endswith('/>'):
                    stack.append(node)
        write(token)


def format_structured(text, syntax):
    """Change whitespace only; keep JSON tokens and XML lexical content intact."""
    _check_size(text, syntax)
    if syntax == 'text':
        return text
    if syntax == 'json':
        _json(text)
        nodes = None
    else:
        nodes = _xml(text)
    chunks, size = [], 0

    def write(value):
        nonlocal size
        size += len(value)
        if size > MAX_FORMATTED_CHARS:
            raise ValueError(f'Formatted text would exceed {MAX_FORMATTED_CHARS:,} characters.')
        chunks.append(value)

    if syntax == 'json':
        _format_json(text, write)
    else:
        _format_xml(text, nodes, write)
    return ''.join(chunks)
