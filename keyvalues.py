"""Tolerant KeyValues (`.vdf` / `addoninfo.txt`) parser.

The format has no rigid grammar guarantee across community addons, so this
parser accepts quoted or bare tokens, `//` comments and missing final braces.
"""
from __future__ import annotations

from collections import OrderedDict

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


class KeyValuesError(ValueError):
    pass


def _tokenize(text: str):
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n\ufeff":
            i += 1
            continue
        if ch == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if ch in "{}":
            yield ch
            i += 1
            continue
        if ch == '"':
            i += 1
            buf = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append(_ESCAPES.get(nxt, "\\" + nxt))
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            yield ("s", "".join(buf))
            continue
        j = i
        while j < n and text[j] not in ' \t\r\n"{}':
            if text[j] == "/" and text.startswith("//", j):
                break
            j += 1
        if j == i:  # stray character such as a lone quote
            i += 1
            continue
        yield ("s", text[i:j])
        i = j


def parse(text: str) -> OrderedDict:
    """Parse KeyValues text into nested OrderedDicts (duplicate keys -> last wins)."""
    tokens = list(_tokenize(text))
    pos = 0

    def parse_block(depth: int) -> OrderedDict:
        nonlocal pos
        block: OrderedDict = OrderedDict()
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return block
            if tok == "{":  # stray opening brace
                pos += 1
                continue
            key = tok[1]
            pos += 1
            if pos >= len(tokens):
                block[key] = ""
                return block
            nxt = tokens[pos]
            if nxt == "{":
                pos += 1
                block[key] = parse_block(depth + 1)
            elif nxt == "}":
                block[key] = ""
            else:
                block[key] = nxt[1]
                pos += 1
        if depth > 0:
            raise KeyValuesError("unbalanced braces")
        return block

    root = parse_block(0)
    return root
