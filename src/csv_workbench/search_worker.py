"""Qt-free RE2 service. Native engine imports happen only inside its child."""

import pickle


def replacement_tokens(template, groups, names):
    tokens, literal, position = [], [], 0
    while position < len(template):
        character = template[position]
        if character != "\\":
            literal.append(character)
            position += 1
            continue
        if template[position:position + 2] == "\\\\":
            literal.append("\\")
            position += 2
            continue
        if template[position:position + 3] != "\\g<":
            raise ValueError(r"Regex replacement accepts only \g<...> captures and \\ escapes.")
        end = template.find(">", position + 3)
        if end < 0:
            raise ValueError("Unclosed replacement capture reference.")
        reference = template[position + 3:end]
        if reference.isascii() and reference.isdecimal():
            reference = reference.lstrip("0") or "0"
            if len(reference) > 5 or int(reference) > groups:
                raise ValueError("Unknown replacement capture.")
            reference = int(reference)
        elif reference in names:
            reference = names[reference]
        else:
            raise ValueError("Unknown replacement capture.")
        if literal:
            tokens.append((False, "".join(literal)))
            literal = []
        tokens.append((True, reference))
        position = end + 1
    if literal:
        tokens.append((False, "".join(literal)))
    return tokens


def _spans(pattern, value, word):
    from csv_workbench.search import MATCH_LIMIT, whole_word

    position = count = 0
    matches = iter(pattern.finditer(value))
    while (match := next(matches, None)) is not None:
        start, end = match.span()
        if start < position:
            continue
        count += 1
        if count > MATCH_LIMIT:
            raise ValueError(f"Regex cells are limited to {MATCH_LIMIT:,} candidate matches.")
        accepted = not word or whole_word(value, start, end)
        if accepted:
            yield match
        elif end > start:
            position = start + 1
            matches = iter(pattern.finditer(value, position))
            continue
        if start == end:
            if end == len(value):
                return
            position = end + 1
        else:
            position = end


def _replace(pattern, value, tokens, word, first):
    from csv_workbench.search import OUTPUT_BYTES

    pieces, previous, count, size = [], 0, 0, 0

    def append(piece):
        nonlocal size
        if not piece:
            return
        size += len(piece.encode("utf-8"))
        if size > OUTPUT_BYTES:
            raise ValueError(f"Regex output cells are limited to {OUTPUT_BYTES:,} UTF-8 bytes.")
        pieces.append(piece)

    for match in _spans(pattern, value, word):
        start, end = match.span()
        append(value[previous:start])
        for capture, token in tokens:
            append((match.group(token) or "") if capture else token)
        previous, count = end, count + 1
        if first:
            break
    append(value[previous:])
    return "".join(pieces), count


def serve(connection):
    from csv_workbench.search import (
        BATCH_BYTES,
        BATCH_CELLS,
        CAPTURE_LIMIT,
        CELL_BYTES,
        ENGINE_BYTES,
        RESPONSE_BYTES,
    )

    def send(success, value):
        response = pickle.dumps((success, value), protocol=5)
        if len(response) > RESPONSE_BYTES:
            response = pickle.dumps((False, "Regex response exceeded its 16 MiB limit."))
        connection.send_bytes(response)

    try:
        import re2

        send(True, "ready")
        pattern = spec = tokens = None
        while True:
            command = connection.recv()
            operation = command[0]
            try:
                if operation == "compile":
                    _, spec, replacement = command
                    options = re2.Options()
                    options.max_mem = ENGINE_BYTES
                    options.log_errors = False
                    options.case_sensitive = spec.match_case
                    pattern = re2.compile(spec.text, options=options)
                    re2.purge()
                    if pattern.groups > CAPTURE_LIMIT:
                        raise ValueError(f"Regex patterns are limited to {CAPTURE_LIMIT} captures.")
                    tokens = (replacement_tokens(replacement, pattern.groups, pattern.groupindex)
                              if replacement is not None else None)
                    send(True, pattern.groups)
                    continue
                if operation not in {"match", "replace"} or pattern is None:
                    raise ValueError("Invalid regex service request.")
                _, values, first = command
                if len(values) > BATCH_CELLS:
                    raise ValueError("Regex batch has too many cells.")
                if sum(len(value.encode("utf-8")) for value in values if value is not None) > BATCH_BYTES:
                    raise ValueError("Regex batch exceeded its 1 MiB input limit.")
                answer, size = [], 0
                for value in values:
                    if value is not None and len(value.encode("utf-8")) > CELL_BYTES:
                        raise ValueError("Regex input cell exceeded its 1 MiB limit.")
                    if operation == "match":
                        result = value is not None and next(_spans(pattern, value, spec.whole_word), None) is not None
                    else:
                        if tokens is None:
                            raise ValueError("No regex replacement was prepared.")
                        result = ((None, 0) if value is None else
                                  _replace(pattern, value, tokens, spec.whole_word, first))
                        size += len(result[0].encode("utf-8")) if result[0] is not None else 0
                        if size > RESPONSE_BYTES:
                            raise ValueError("Regex response exceeded its 16 MiB limit.")
                    answer.append(result)
                    if operation == "replace" and first and result[1]:
                        break
                send(True, answer)
            except (re2.error, ValueError, OverflowError, MemoryError, TypeError, IndexError) as exc:
                send(False, f"Regex: {str(exc)[:1000]}")
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        connection.close()
