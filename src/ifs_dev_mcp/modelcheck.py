"""Checks on model files that IFS's parser and generator let through, but that fail later.

`validate` adds these to the parser's syntax diagnostics.
"""

from __future__ import annotations

import xml.parsers.expat


def entity_problems(text: str) -> list[tuple[int, int, str]]:
    """(line, column, message) for each problem in an .entity file's XML.

    A key attribute (IS_PRIMARY_KEY or IS_PARENT_KEY 1) marked IS_PUBLIC 1: the generator
    always adds keys to Public_Rec in the .api, so a public key is added a second time and the
    package spec fails to compile on deploy (PLS-00410). IFS Core never marks a key public.
    Malformed XML gives no problems here; the parser's diagnostics report it.
    """
    p = xml.parsers.expat.ParserCreate()
    stack: list[str] = []
    attrs: list[dict[str, str | tuple[int, int]]] = []
    cur: dict | None = None
    field: str | None = None

    def start(tag: str, _attrs: dict) -> None:
        nonlocal cur, field
        tag = tag.rsplit(":", 1)[-1]
        if tag == "ATTRIBUTE" and stack[1:] == ["ATTRIBUTES"]:  # <ENTITY><ATTRIBUTES><ATTRIBUTE>
            cur = {"at": (p.CurrentLineNumber, p.CurrentColumnNumber + 1)}
        elif cur is not None and len(stack) == 3:
            field = tag
            cur[tag] = ""
        stack.append(tag)

    def end(_tag: str) -> None:
        nonlocal cur, field
        stack.pop()
        if cur is not None and len(stack) == 2:
            attrs.append(cur)
            cur = None
        elif len(stack) == 3:
            field = None

    def chars(data: str) -> None:
        if cur is not None and field is not None and len(stack) == 4:
            cur[field] += data

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(text, True)
    except xml.parsers.expat.ExpatError:
        return []
    out = []
    for a in attrs:
        flag = lambda k: str(a.get(k, "")).strip() == "1"  # noqa: E731
        if flag("IS_PUBLIC") and (flag("IS_PRIMARY_KEY") or flag("IS_PARENT_KEY")):
            line, col = a["at"]
            name = str(a.get("NAME", "")).strip() or "?"
            out.append((line, col, f"{name} is a key attribute marked public (IS_PUBLIC 1). The generator always "
                                   "puts keys in Public_Rec, so the .api gets it twice and fails to compile on "
                                   "deploy (PLS-00410 duplicate fields). Set IS_PUBLIC to 0."))
    return out
