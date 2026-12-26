"""Database change scripts (.cdb) from generated create scripts (.cre).

Cust components don't deploy the .cre the generator writes, so new tables, and columns added
to Core tables, reach the database through a .cdb. Its blocks are the .cre's blocks: the whole
.cre for a new Cust entity, and for a Core entity only what the Cust layer adds (compared with
the .cre generated from Core alone). Anything an existing .cdb in the workspace already creates
is left out, so a new script doesn't repeat earlier ones.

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


@dataclass
class Block:
    section: str
    lines: list[str]
    table: str = ""  # table_name_ of a Create_Or_Replace_Table block
    name: str = ""  # index/sequence name, or the table for a table block
    columns: dict[str, str] = field(default_factory=dict)  # column -> its Set_Table_Column line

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
    for ln in text.replace("\r\n", "\n").split("\n"):
        m = SECTION.match(ln)
        if m and cur is None:
            section = m.group(1)
            continue
        if cur is None:
            s = ln.strip()
            if not s or (s.startswith("--") and not s.startswith("-- [IFS COMPLETE BLOCK")):
                continue
            cur = Block(section, [])
        cur.lines.append(ln.rstrip())
        if ln.strip() == "/":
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


def changed_from_core(cre: list[Block], base: list[Block]) -> list[str]:
    """Core columns whose definition the Cust layer changes (in neither the base nor new)."""
    base_cols = {c: ln for b in base if b.is_table for c, ln in b.columns.items()}
    return [c for b in cre if b.is_table for c, ln in b.columns.items()
            if c in base_cols and " ".join(base_cols[c].split()) != " ".join(ln.split())]


def sign_column(sign: str) -> str:
    """The Sign column of a history line: the configured signature, or the placeholder SIGN."""
    return (sign.strip() or "SIGN").ljust(6) + "  "


def file_name(description: str, component: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    desc = re.sub(r"[^A-Za-z0-9]+", "", description.title() if " " in description else description)
    return f"{today.strftime('%m%d%y')}_{desc}_{component.capitalize()}.cdb"


def render(blocks: list[Block], name: str, component: str, history: str, today: dt.date | None = None,
           sign: str = "") -> str:
    today = today or dt.date.today()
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
        f"--  {today.strftime('%m%d%y')}  {sign_column(sign)}{history}",
        rule,
        "",
    ]
    section = None
    for b in blocks:
        if b.section != section:
            section = b.section
            head = "-" * 20 + f" {section} "
            out += ["", rule, head + "-" * max(1, 77 - len(head)), rule, ""]
        out += [*b.lines, "", ""]
    return "\n".join(out).rstrip() + "\n"


def read_cdbs(cust: Path) -> list[tuple[Path, list[Block]]]:
    """Every .cdb in the Cust workspace, parsed (a workspace has a few dozen at most)."""
    out = []
    for p in sorted(cust.glob("*/source/*/database/*.cdb")):
        try:
            out.append((p, parse(p.read_text("utf-8", errors="replace"))))
        except OSError:
            pass
    return out
