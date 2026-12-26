"""Database change scripts (.cdb) from generated create scripts (.cre).

Cust components don't deploy the .cre the generator writes, so new tables, and columns added
to Core tables, reach the database through a .cdb. Its blocks are the .cre's blocks: the whole
.cre for a new Cust entity, and for a Core entity only what the Cust layer adds (compared with
the .cre generated from Core alone). Anything an existing .cdb in the workspace already creates
is left out, so a new script doesn't repeat earlier ones.

A feature keeps one .cdb for its whole life: several entities go in one file (each table followed
by its indexes and sequences, parents first), and later additions extend that file (`extend`)
instead of starting a new dated one.

The layout follows the .cdb files in a real 25R1 Cust workspace: Developer Studio's "Template
Version 2.6" header, `<MMDDYY>_<Description>_<Component>.cdb` in <comp>/source/<comp>/database,
and the .cre's section headers and blocks.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

SECTION = re.compile(r"^-{20} ([A-Z][A-Z ]+[A-Z]) -+\s*$")
COLUMN = re.compile(r"^\s*Database_SYS\.Set_Table_Column\(columns_,\s*'([A-Z0-9_$#]+)',\s*'")
NAME = re.compile(r"^\s*(table|index|sequence)_name_\s+VARCHAR2\(\d+\)\s*:=\s*'([^']+)'", re.I)
SEQUENCE = re.compile(r"Database_SYS\.Create_Sequence\(\s*'([^']+)'", re.I)
HISTORY_RULE = re.compile(r"^--\s+-{6}\s+-{6}\s+-+\s*$")


@dataclass
class Block:
    section: str
    lines: list[str]
    table: str = ""  # table_name_ of a Create_Or_Replace_Table block
    name: str = ""  # index/sequence name, or the table for a table block
    columns: dict[str, str] = field(default_factory=dict)  # column -> its Set_Table_Column line
    start: int = -1  # first and last line of the block in the parsed text (0-based)
    end: int = -1

    @property
    def is_table(self) -> bool:
        return any("Create_Or_Replace_Table" in ln for ln in self.lines)

    def key(self) -> str:
        return " ".join(" ".join(self.lines).split())


def parse(text: str) -> list[Block]:
    """The blocks of a .cre or .cdb, each with the section it's in. A block runs from its first
    code line (or `-- [IFS COMPLETE BLOCK` marker) to the line holding only `/`."""
    blocks: list[Block] = []
    section, cur = "", None
    for i, ln in enumerate(text.replace("\r\n", "\n").split("\n")):
        m = SECTION.match(ln)
        if m and cur is None:
            section = m.group(1)
            continue
        if cur is None:
            s = ln.strip()
            if not s or (s.startswith("--") and not s.startswith("-- [IFS COMPLETE BLOCK")):
                continue
            cur = Block(section, [], start=i)
        cur.lines.append(ln.rstrip())
        if ln.strip() == "/":
            cur.end = i
            _describe(cur)
            blocks.append(cur)
            cur = None
    return blocks


def _describe(b: Block) -> None:
    names = {}
    for ln in b.lines:
        m = NAME.match(ln)
        if m:
            names[m.group(1).lower()] = m.group(2).upper()
        m = SEQUENCE.search(ln)
        if m:
            names.setdefault("sequence", m.group(1).upper())
    if b.is_table:
        b.table = b.name = names.get("table", "")
        for ln in b.lines:
            m = COLUMN.match(ln)
            if m:
                b.columns[m.group(1)] = ln
    else:
        b.name = names.get("index") or names.get("sequence") or ""
        b.table = names.get("table", "")


def changes(cre: list[Block], base: list[Block] | None, done: list[tuple[Path, list[Block]]]
            ) -> tuple[list[Block], dict[str, list[str]]]:
    """The blocks a new .cdb needs: what `cre` has beyond `base` (None for a new table), minus
    what existing .cdb files (`done`) already create. Also returns what was left out, by file."""
    base = base or []
    base_cols = {c: " ".join(ln.split()) for b in base if b.is_table for c, ln in b.columns.items()}
    base_keys = {b.key() for b in base}
    where: dict[tuple, str] = {}
    for path, blocks in done:
        for b in blocks:
            if b.is_table:
                for c in b.columns:
                    where.setdefault((b.table, c), path.name)
            else:
                where.setdefault(("", b.name or b.key()), path.name)
                where.setdefault(("", b.key()), path.name)
    out: list[Block] = []
    skipped: dict[str, list[str]] = {}
    for b in cre:
        if b.is_table:
            cols = {}
            for c, ln in b.columns.items():
                if base_cols.get(c) == " ".join(ln.split()):
                    continue
                f = where.get((b.table, c))
                if f:
                    skipped.setdefault(f, []).append(c)
                else:
                    cols[c] = ln
            if cols:
                lines = [ln for ln in b.lines if not COLUMN.match(ln) or COLUMN.match(ln).group(1) in cols]
                out.append(Block(b.section, lines, b.table, b.name, cols))
        elif b.key() not in base_keys:
            f = where.get(("", b.name)) if b.name else None
            f = f or where.get(("", b.key()))
            if f:
                skipped.setdefault(f, []).append(b.name or f"a block in {b.section}")
            else:
                out.append(b)
    return out, skipped


def redefined(cre: list[Block], base: list[Block] | None, done: list[tuple[Path, list[Block]]]
              ) -> list[tuple[str, str]]:
    """Columns an existing .cdb creates with another definition than `cre` has: (column, file).
    `changes` leaves them out like any column already scripted."""
    base_cols = {c: " ".join(ln.split()) for b in base or [] if b.is_table for c, ln in b.columns.items()}
    defs: dict[tuple[str, str], tuple[str, str]] = {}
    for path, blocks in done:
        for b in blocks:
            if b.is_table:
                for c, ln in b.columns.items():
                    defs.setdefault((b.table, c), (" ".join(ln.split()), path.name))
    out = []
    for b in cre:
        if b.is_table:
            for c, ln in b.columns.items():
                norm = " ".join(ln.split())
                d = defs.get((b.table, c))
                if base_cols.get(c) != norm and d and d[0] != norm:
                    out.append((c, d[1]))
    return out


def changed_from_core(cre: list[Block], base: list[Block]) -> list[str]:
    """Core columns whose definition the Cust layer changes (in neither the base nor new)."""
    base_cols = {c: ln for b in base if b.is_table for c, ln in b.columns.items()}
    return [c for b in cre if b.is_table for c, ln in b.columns.items()
            if c in base_cols and " ".join(base_cols[c].split()) != " ".join(ln.split())]


def sign_column(sign: str) -> str:
    """The Sign column of a history line: the configured signature, or the placeholder SIGN."""
    return (sign.strip() or "SIGN").ljust(6) + "  "


def _desc(description: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", description.title() if " " in description else description)


def file_name(description: str, component: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    return f"{today.strftime('%m%d%y')}_{_desc(description)}_{component.capitalize()}.cdb"


def _file_date(path: Path) -> dt.date:
    try:
        return dt.datetime.strptime(path.name[:6], "%m%d%y").date()
    except ValueError:
        return dt.date.min


def feature_file(folder: Path, description: str, component: str) -> tuple[Path | None, list[Path]]:
    """The feature's existing .cdb in a component's database folder: `<MMDDYY>_<Description>_
    <Component>.cdb` (or without the component), whatever its date. With several, the newest,
    and the others."""
    pat = re.compile(rf"^\d{{6}}_{re.escape(_desc(description))}(_{re.escape(component)})?\.cdb$", re.I)
    found = sorted((p for p in folder.glob("*.cdb") if pat.match(p.name)), key=_file_date, reverse=True)
    return (found[0], found[1:]) if found else (None, [])


def header(section: str) -> list[str]:
    """A section header as in the .cre: rule, '---- TITLE ----', rule (77 wide)."""
    rule = "-" * 77
    head = "-" * 20 + f" {section} "
    return [rule, head + "-" * max(1, 77 - len(head)), rule]


def _emit(blocks: list[Block], section: str | None) -> list[str]:
    """Blocks as a .cdb holds them, with a section header whenever the section changes."""
    out: list[str] = []
    for b in blocks:
        if b.section != section:
            section = b.section
            out += ["", *header(section), ""]
        out += [*b.lines, "", ""]
    return out


def history_line(history: str, today: dt.date, sign: str = "") -> str:
    return f"--  {today.strftime('%m%d%y')}  {sign_column(sign)}{history}"


def render(blocks: list[Block], name: str, component: str, history: str | list[str],
           today: dt.date | None = None, sign: str = "") -> str:
    """A new .cdb. `history` is one history line, or several (one per entity)."""
    today = today or dt.date.today()
    history = [history] if isinstance(history, str) else history
    rule = "-" * 77
    out = [
        rule,
        f"--  Module : {component.upper()}",
        "--",
        f"--  File   : {name}",
        "--",
        "--  IFS Developer Studio Template Version 2.6",
        "--",
        "--  Date    Sign    History",
        "--  ------  ------  ---------------------------------------------------------",
        *(history_line(h, today, sign) for h in history),
        rule,
        "",
        *_emit(blocks, None),
    ]
    return "\n".join(out).rstrip() + "\n"


def extend(text: str, groups: list[list[Block]], history: list[str], today: dt.date | None = None,
           sign: str = "") -> tuple[str, list[str]]:
    """An existing .cdb (`text`) with more blocks; `groups` has one list per entity, in order.
    A table the file already creates gets its new columns in its own Create_Or_Replace_Table
    block, and its new indexes and sequences after its last block. Any other table goes at the
    end of the file, followed by its indexes and sequences. The history lines go on top (newest
    first). Returns the new text, in the file's line endings, and where each addition went (line
    numbers of the existing file)."""
    today = today or dt.date.today()
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    blocks = parse(text)
    inserts: list[tuple[int, list[str]]] = []
    where: list[str] = []
    tail: list[str] = []
    for group in groups:
        table = next((b for b in group if b.is_table), None)
        name = table.table if table else next((b.table for b in group if b.table), "")
        home = next((b for b in blocks if b.is_table and name and b.table == name), None)
        if home is None:
            tail += ["", "", *_emit(group, None)]
            where.append(f"at the end of the file: {', '.join(b.name for b in group)}")
            continue
        if table:
            last = max((i for i in range(home.start, home.end + 1) if COLUMN.match(lines[i])),
                       default=home.start)
            inserts.append((last + 1, [ln for ln in table.lines if COLUMN.match(ln)]))
            where.append(f"after line {last + 1}, in the {name} block: columns {', '.join(table.columns)}")
        rest = [b for b in group if not b.is_table]
        if rest:
            # After the table's last block: the blocks up to the next table block are its own.
            end, nxt = home, None
            for b in blocks:
                if b.start <= home.start:
                    continue
                if b.is_table:
                    nxt = b
                    break
                end = b
            add = ["", "", *_emit(rest, end.section)[:-2]]
            between = lines[end.end + 1:nxt.start] if nxt else []
            if nxt and rest[-1].section != nxt.section and not any(SECTION.match(ln) for ln in between):
                add += ["", "", "", *header(nxt.section)]  # keep the next table in its section
            inserts.append((end.end + 1, add))
            where.append(f"after line {end.end + 1}, after the last {name} block: {', '.join(b.name for b in rest)}")
    rule = next((i for i, ln in enumerate(lines) if HISTORY_RULE.match(ln)), None)
    if rule is None:
        where.append("no history table found in the file: add the history line by hand")
    else:
        inserts.append((rule + 1, [history_line(h, today, sign) for h in history]))
        where.insert(0, f"after line {rule + 1}, on top of the history: {len(history)} line(s)")
    for at, new in sorted(inserts, key=lambda x: x[0], reverse=True):
        lines[at:at] = new
    if tail:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += tail
        while lines and not lines[-1].strip():
            lines.pop()
        lines.append("")
    return nl.join(lines), where


def read_cdbs(cust: Path) -> list[tuple[Path, list[Block]]]:
    """Every .cdb in the Cust workspace, parsed (a workspace has a few dozen at most)."""
    out = []
    for p in sorted(cust.glob("*/source/*/database/*.cdb")):
        try:
            out.append((p, parse(p.read_text("utf-8", errors="replace"))))
        except OSError:
            pass
    return out
