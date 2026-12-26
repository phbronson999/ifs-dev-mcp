"""Correct starting files and XML snippets for Cust changes.

The templates follow the vault's skills (marble-entity, marble-enumeration, marble-utility,
marble-plsql, marble-views-storage, marble-projection, marble-client), which were checked by
generating real files. Tests generate every scaffold to keep them honest.

Override stubs copy the exact signature from the layer below: the Cust workspace's own file
(if the method is already overridden there), Core's .plsql, or the generated -Base.plsql. Methods
that exist only in generated code need a reference generation: the unit's Core files are copied
into a private reference workspace and generated there, because the generator writes its output
next to the real folder of the file it generates (never generate a Core file in place).
A new Cust entity has no Core files: its own generated -Base.plsql (in build/gen) is the layer below.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import difflib
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from . import cdb, preferences
from .codegen import (GENERATE_REQUEST, CodegenError, LspClient, _unknown_method, check_result, from_uri,
                      request_changed, to_uri)
from .config import DATA_DIR, Settings
from .coreview import core_view

MODEL_KINDS = ("entity", "enumeration", "utility", "projection", "client", "fragment")
SOURCE_KINDS = ("plsql", "plsvc", "views", "storage")
KINDS = ("entity", "enumeration", "lookup", "utility", "plsql", "plsvc", "views", "storage", "projection", "client",
         "fragment")
# The model file a -Cust source file belongs to (checked against a real 25R1 workspace).
SOURCE_MODELS = {"plsql": ("entity", "utility"), "views": ("entity", "utility"),
                 "storage": ("entity", "utility"), "plsvc": ("projection", "fragment")}
NS = {
    "entity": "urn:ifsworld-com:schemas:entity_entity",
    "enumeration": "urn:ifsworld-com:schemas:enumeration_enumeration",
    "utility": "urn:ifsworld-com:schemas:utility_utility",
}
XSI = 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
EMPTY_CGP = ["<CODE_GENERATION_PROPERTIES>", "   <CODE_GENERATION_PROPERTIES>", "   </CODE_GENERATION_PROPERTIES>", "</CODE_GENERATION_PROPERTIES>"]
PLSQL_SECTIONS = [
    "PUBLIC DECLARATIONS",
    "PRIVATE DECLARATIONS",
    "LU SPECIFIC IMPLEMENTATION METHODS",
    "LU SPECIFIC PRIVATE METHODS",
    "LU SPECIFIC PROTECTED METHODS",
    "LU SPECIFIC PUBLIC METHODS",
    "LU CUST NEW METHODS",
]
PROJECTION_SECTIONS = [
    "FRAGMENTS", "MAIN ENTRY POINTS", "ENTITY DETAILS", "ENUMERATIONS", "QUERIES", "ACTIONS",
    "FUNCTIONS", "STRUCTURES", "VIRTUALS", "SUMMARIES", "SINGLETONS",
]
CLIENT_SECTIONS = [
    "FRAGMENTS", "NAVIGATOR ENTRIES", "MAIN PAGES", "COMMANDS", "SELECTORS", "GROUPS", "LISTS",
    "DIALOGS", "SINGLETONS", "CHARTS", "CALENDERS", "SHEETS", "STATE INDICATORS", "TREES", "PLUGINS",
    "IMAGE VIEWERS",
]
FRAGMENT_SECTIONS = ["FRAGMENTS", "CLIENT FRAGMENTS", "PROJECTION FRAGMENTS"]
DATATYPES = ("TEXT", "NUMBER", "DATE", "TIMESTAMP", "TIME", "ENUMERATION", "LOOKUP", "BOOLEAN",
             "INTEGER", "LONG_TEXT", "BINARY", "ALPHA", "IDENTITY")
# A /LIST column holds several delimited values; without a declare type the generator sizes it
# for one value (VARCHAR2(20) for a lookup with a TEXT(10) key). Core's lookup lists use 4000.
LIST_DECLARE_TYPE = "VARCHAR2(4000)"
VALIDITIES = ("ActiveHiddenBlocked", "ActiveBlocked", "ActiveHidden", "DateInterval")
# A new lookup entity, as the Cust workspace's lookups are written (marble-entity skill, "Lookup Entity").
LOOKUP_PROPERTIES = {"DB_IMPLEMENTATION": "lookup", "DB_OBJVERSION_STYLE": "number", "DB_SORT_COLUMN": "SEQ_NO"}
DIAGRAMS = ["   <DIAGRAMS>", "      <DIAGRAM>", "         <NAME>State Machine</NAME>",
            "         <DIAGRAM_TYPE>STATE_MACHINE</DIAGRAM_TYPE>", "      </DIAGRAM>", "   </DIAGRAMS>"]


SIGN_NOTE = ("Replace SIGN in the history line with your signature (set `sign` in the config, or "
             "IFS_DEV_MCP_SIGN, to have it filled in).")


class ScaffoldError(Exception):
    pass


def _x(v: str) -> str:
    return escape(str(v), {'"': "&quot;", "'": "&apos;"})


def _snake(name: str) -> str:
    """CustomerOrder -> customer_order (IFS splits at every capital)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _seed_note(name: str, pairs: list[tuple[str, str]]) -> str:
    """The note on seeding a new lookup's values in a .ins, with an example INSERT of (column, value)."""
    cols, vals = ", ".join(c for c, _ in pairs), ", ".join(v for _, v in pairs)
    return (f"Seed values go in a .ins next to the .cdb (marble-views-storage skill, \".ins\"), as plain INSERTs, not "
            f"through {name}'s API: the .ins runs before the packages exist. For example: INSERT INTO "
            f"{_snake(name).upper()}_TAB ({cols}) SELECT {vals} FROM DUAL; "
            "A build runs the .ins; a Developer Studio deploy doesn't, so deploy it by hand there.")


def _divider(title: str, width: int = 77) -> str:
    """Developer Studio's centered section divider, e.g. '---- MAIN PAGES ----' (77 wide)."""
    inner = f" {title} "
    left = (width - len(inner)) // 2
    return "-" * left + inner + "-" * (width - len(inner) - left)


def _plsql_marker(title: str) -> str:
    """'-------------------- LU CUST NEW METHODS ----...' as in the IFS template (77 wide)."""
    head = "-" * 20 + f" {title} "
    return head + "-" * max(1, 77 - len(head))


def _history_header(unit_line: str, component: str, sign: str = "") -> list[str]:
    today = dt.date.today().strftime("%y%m%d")
    return [
        "-" * 77,
        "--",
        f"--  {unit_line}",
        f"--  Component:    {component}",
        "--",
        "--  IFS Developer Studio Template Version 3.0",
        "--",
        "--  Date    Sign    History",
        "--  ------  ------  ---------------------------------------------------------",
        f"--  {today}  {cdb.sign_column(sign)}<describe the change>",
        "-" * 77,
    ]


# --------------------------------------------------------------------------------------
# XML snippets
# --------------------------------------------------------------------------------------


def parse_flags(flags: str) -> dict[str, int]:
    """Attribute control flags (e.g. 'A-IUL', 'KMI-L') -> IS_* values, per the marble-entity skill."""
    f = flags.strip().upper()
    if not re.fullmatch(r"[KPA][M-][I-][UN-][L-]", f):
        raise ScaffoldError(
            f"flags {flags!r} must be five characters: K/P/A, M/-, I/-, U/N/-, L/- (for example A-IUL, KMI-L, A-IN-)"
        )
    return {
        "IS_PRIMARY_KEY": int(f[0] in "KP"),
        "IS_PARENT_KEY": int(f[0] == "P"),
        "IS_MANDATORY": int(f[1] == "M"),
        "IS_SERVER_GENERATED": int(f[2] == "-"),
        "IS_UPDATE_ALLOWED": int(f[3] in "UN"),
        "IS_UPDATE_ALLOWED_IF_NULL": int(f[3] == "N"),
        "IS_DEFAULT_LOV": int(f[4] == "L"),
    }


def _cgp(props: dict[str, str], indent: str) -> list[str]:
    if not props:
        return []
    bad = [k for k in props if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(k))]
    if bad:
        raise ScaffoldError(f"code generation properties are UPPER_SNAKE (LABEL_TEXT, DB_SQL_IMPLEMENTATION), not {', '.join(map(str, bad))}")
    out = [f"{indent}<CODE_GENERATION_PROPERTIES>", f"{indent}   <CODE_GENERATION_PROPERTIES>"]
    for k in sorted(props):  # alphabetical inside the inner block
        out.append(f"{indent}      <{k}>{_x(props[k])}</{k}>")
    out += [f"{indent}   </CODE_GENERATION_PROPERTIES>", f"{indent}</CODE_GENERATION_PROPERTIES>"]
    return out


def attribute_xml(
    name: str,
    datatype: str,
    flags: str = "A-IU-",
    length: int | None = None,
    precision: int | None = None,
    format: str | None = None,
    enumeration: str | None = None,
    boolean_values: tuple[str, str] | None = None,
    derived: bool = False,
    public: bool | None = None,
    properties: dict[str, str] | None = None,
    indent: str = "      ",
) -> str:
    """One <ATTRIBUTE> block, elements in the order the generator expects.

    Keys (flags K... or P...) are never public, as in Core: the generator always puts keys in
    Public_Rec, and a public key adds them a second time (PLS-00410 when the .api is deployed).
    A /LIST attribute (format LIST) gets a column declare type wide enough for several values."""
    dtype = datatype.strip().upper()
    if dtype not in DATATYPES:
        raise ScaffoldError(f"datatype {datatype!r} must be one of {', '.join(DATATYPES)} (not STRING/VARCHAR2/CLOB)")
    if dtype in ("TEXT", "ALPHA") and not length:
        raise ScaffoldError(f"{dtype} needs a length")
    if dtype in ("ENUMERATION", "LOOKUP") and not enumeration:
        raise ScaffoldError(f"{dtype} needs enumeration (the enumeration or lookup entity name)")
    if dtype == "BOOLEAN" and not boolean_values:
        raise ScaffoldError("BOOLEAN needs boolean_values, e.g. ['Yes', 'No']")
    isf = parse_flags(flags)
    key = bool(isf["IS_PRIMARY_KEY"])
    if public is None:
        public = not key
    elif public and key:
        raise ScaffoldError(f"{name} is a key, and keys are never public: the generator already puts keys in Public_Rec, "
                            "so a public key is added twice and the .api fails to compile (PLS-00410)")
    format = format.strip().lstrip("/").upper() if format else None
    if format == "LIST":
        if dtype not in ("ENUMERATION", "LOOKUP"):
            raise ScaffoldError("/LIST is only for ENUMERATION and LOOKUP attributes")
        properties = {"DB_TABLE_COLUMN_DECLARE_TYPE": LIST_DECLARE_TYPE, **(properties or {})}
    i2 = indent + "   "
    out = [f"{indent}<ATTRIBUTE>", *_cgp(properties or {}, i2), f"{i2}<NAME>{_x(name)}</NAME>"]
    order = ["IS_PRIMARY_KEY", "IS_PARENT_KEY", "IS_PUBLIC", "IS_MANDATORY", "IS_SERVER_GENERATED",
             "IS_UPDATE_ALLOWED", "IS_UPDATE_ALLOWED_IF_NULL", "IS_DEFAULT_LOV", "IS_QUERYABLE", "IS_DERIVED"]
    vals = {**isf, "IS_PUBLIC": int(public), "IS_QUERYABLE": 1, "IS_DERIVED": int(derived)}
    out += [f"{i2}<{k}>{vals[k]}</{k}>" for k in order]
    out.append(f"{i2}<DATATYPE>{dtype}</DATATYPE>")
    if length:
        out.append(f"{i2}<LENGTH>{int(length)}</LENGTH>")
    if precision is not None:
        out.append(f"{i2}<PRECISION>{int(precision)}</PRECISION>")
    if enumeration:
        out.append(f"{i2}<ENUMERATION_NAME>{_x(enumeration)}</ENUMERATION_NAME>")
    if format:  # after ENUMERATION_NAME, as in every Core /LIST attribute
        out.append(f"{i2}<FORMAT>{_x(format)}</FORMAT>")
    if boolean_values:
        t, f = boolean_values
        out += [f"{i2}<BOOLEAN_TRUE_VALUE>{_x(t)}</BOOLEAN_TRUE_VALUE>", f"{i2}<BOOLEAN_FALSE_VALUE>{_x(f)}</BOOLEAN_FALSE_VALUE>"]
    out.append(f"{indent}</ATTRIBUTE>")
    return "\n".join(out)


_KEY = re.compile(r"\s*([A-Za-z][A-Za-z0-9_]*)(?:\s+in\s+([A-Za-z][A-Za-z0-9_]*))?\s*")
_METHOD_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def parse_key(key: str) -> tuple[str, str | None]:
    """A reference key as in the text syntax: 'Contract', or 'AgencyId in DirectorRef' for a key
    brought in by another reference -> (attribute, that reference or None)."""
    m = _KEY.fullmatch(str(key))
    if not m:
        raise ScaffoldError(f"key {key!r}: write an attribute name, or 'Attr in OtherRef' for a value another reference brings in")
    return m.group(1), m.group(2)


def reference_xml(
    name: str,
    to_entity: str,
    keys: list[str],
    target_keys: list[str] | None = None,
    use: list[tuple] | None = None,
    delete_behaviour: str | None = None,
    parent: bool = False,
    properties: dict[str, str] | None = None,
    indent: str = "      ",
    view_reference: bool = False,
    delete_custom: list[str] | None = None,
) -> str:
    """One <ASSOCIATION> block (a reference). `keys` are this entity's attributes, in the
    target's key order ('Attr in OtherRef' for a key another reference brings in, which writes
    REFERENCE_ALIAS); `target_keys` only when the target's key names differ. `use` brings in
    target attributes as (column, alias[, label]) tuples; each needs a matching derived
    attribute. `delete_custom` is [check method, delete method] for CUSTOM/CUSTOMLIST delete
    behaviour (either may be empty)."""
    if not keys:
        raise ScaffoldError("a reference needs at least one key attribute")
    parsed = [parse_key(k) for k in keys]
    if target_keys and len(target_keys) != len(keys):
        raise ScaffoldError("target_keys must have one entry per key")
    db = (delete_behaviour or "").upper()
    if db and db not in ("NOCHECK", "CASCADE", "CUSTOM", "CUSTOMLIST"):
        raise ScaffoldError("delete_behaviour must be NOCHECK, CASCADE, CUSTOM or CUSTOMLIST (omit for restricted)")
    custom = None
    if db in ("CUSTOM", "CUSTOMLIST"):
        if not delete_custom or len(delete_custom) != 2 or not any(m.strip() for m in delete_custom):
            raise ScaffoldError(f"delete_behaviour {db} needs delete_custom [check method, delete method] "
                                "(either may be empty, not both), e.g. [\"Check_Remove__\", \"\"]")
        bad = [m for m in delete_custom if m.strip() and not _METHOD_NAME.fullmatch(m.strip())]
        if bad:
            raise ScaffoldError(f"delete_custom: {', '.join(bad)} isn't a method name")
        private = [m.strip() for m in delete_custom if m.strip().endswith("___")]
        if private:
            raise ScaffoldError(f"delete_custom: {', '.join(private)} ends in ___ (an implementation method). "
                                "The methods must be public package methods (declared in the package spec, "
                                "e.g. ending in __ or none); Reference_SYS refuses anything else")
        custom = f"({delete_custom[0].strip()},{delete_custom[1].strip()})"
    elif delete_custom:
        raise ScaffoldError("delete_custom goes with delete_behaviour CUSTOM or CUSTOMLIST")
    i2, i3, i4 = indent + "   ", indent + "      ", indent + "         "
    out = [f"{indent}<ASSOCIATION>", *_cgp(properties or {}, i2), f"{i2}<NAME>{_x(name)}</NAME>",
           f"{i2}<IS_PARENT>{int(parent)}</IS_PARENT>", f"{i2}<IS_VIEW_REFERENCE>{int(view_reference)}</IS_VIEW_REFERENCE>"]
    if db:
        out.append(f"{i2}<DELETE_BEHAVIOUR>{db}</DELETE_BEHAVIOUR>")
    if custom:
        out.append(f"{i2}<DELETE_BEHAVIOUR_CUSTOM>{_x(custom)}</DELETE_BEHAVIOUR_CUSTOM>")
    out.append(f"{i2}<TO_ENTITY>{_x(to_entity)}</TO_ENTITY>")
    out.append(f"{i2}<ATTRIBUTES>")
    for k, ref in parsed:
        out += [f"{i3}<ASSOCIATION_ATTRIBUTE>", f"{i4}<NAME>{_x(k)}</NAME>"]
        if ref:
            out.append(f"{i4}<REFERENCE_ALIAS>{_x(ref)}</REFERENCE_ALIAS>")
        out.append(f"{i3}</ASSOCIATION_ATTRIBUTE>")
    out.append(f"{i2}</ATTRIBUTES>")
    names = [k for k, _ in parsed]
    if target_keys and any(a != b for a, b in zip(names, target_keys)):
        pairs = ",".join(f"{a}->{b}" for a, b in zip(names, target_keys))
        out += [f"{i2}<DB_REFERENCE_KEYS>", f"{i3}<DB_REFERENCE_KEY>",
                f"{i4}<KEYS_LIST>{_x(chr(34) + pairs + chr(34))}</KEYS_LIST>", f"{i3}</DB_REFERENCE_KEY>",
                f"{i2}</DB_REFERENCE_KEYS>"]
    if use:
        out.append(f"{i2}<USE_DEFINITIONS>")
        for col, alias, *rest in use:
            label = rest[0] if rest else None
            out += [f"{i3}<USE_DEFINITION>", f"{i4}<COLUMN_NAME>{_x(col)}</COLUMN_NAME>"]
            if alias:
                out.append(f"{i4}<COLUMN_ALIAS>{_x(alias)}</COLUMN_ALIAS>")
            if label:  # quoted, as in every Core NAME_OF_LABEL
                out.append(f"{i4}<NAME_OF_LABEL>{_x(chr(34) + label.strip(chr(34)) + chr(34))}</NAME_OF_LABEL>")
            out.append(f"{i3}</USE_DEFINITION>")
        out.append(f"{i2}</USE_DEFINITIONS>")
    out.append(f"{indent}</ASSOCIATION>")
    return "\n".join(out)


def use_pairs(columns: list[str] | None, aliases: list[str] | None,
              labels: list[str] | None = None) -> list[tuple[str, str | None, str | None]] | None:
    """use_columns / use_aliases / use_labels (one per column, '' for none) -> reference_xml's `use`."""
    if not columns:
        if aliases or labels:
            raise ScaffoldError("use_aliases and use_labels go with use_columns")
        return None
    aliases = aliases or [""] * len(columns)
    labels = labels or [""] * len(columns)
    if len(aliases) != len(columns):
        raise ScaffoldError("use_aliases needs one entry per use_columns entry")
    if len(labels) != len(columns):
        raise ScaffoldError("use_labels needs one entry per use_columns entry")
    return [(c, a or None, lb or None) for c, a, lb in zip(columns, aliases, labels)]


_TYPE = re.compile(r"([A-Za-z_]+)\s*(?:\(\s*([^()]*?)\s*\))?\s*(?:/\s*([A-Za-z]+))?")


def parse_type(text: str) -> dict:
    """A text-syntax type ('TEXT(100)/UPPERCASE', 'LOOKUP(CExampleColor)/LIST', 'NUMBER') ->
    attribute_xml arguments (datatype, and length/precision/enumeration/format when given)."""
    m = _TYPE.fullmatch(str(text).strip())
    if not m:
        raise ScaffoldError(f"datatype {text!r}: write it as in the text syntax, e.g. TEXT(100), TEXT(5)/UPPERCASE, "
                            "NUMBER, ENUMERATION(CExampleStatus), LOOKUP(CExampleColor)/LIST")
    dtype, arg, fmt = m.group(1).upper(), m.group(2), m.group(3)
    out: dict = {"datatype": dtype}
    if arg:
        if dtype in ("TEXT", "ALPHA", "NUMBER"):
            if not arg.isdigit():
                raise ScaffoldError(f"datatype {text!r}: {dtype}(n) takes a whole number")
            out["length" if dtype != "NUMBER" else "precision"] = int(arg)
        elif dtype in ("ENUMERATION", "LOOKUP"):
            out["enumeration"] = arg
        else:
            raise ScaffoldError(f"datatype {text!r}: {dtype} takes no (...)")
    if fmt:
        out["format"] = fmt.upper()
    return out


ATTRIBUTE_KEYS = ("name", "datatype", "flags", "length", "precision", "format", "enumeration", "boolean_values",
                  "derived", "public", "properties")
ASSOCIATION_KEYS = ("name", "to_entity", "keys", "target_keys", "use_columns", "use_aliases", "use_labels",
                    "delete_behaviour", "delete_custom", "parent", "view_reference", "properties")
STATE_KEYS = ("name", "type", "entry_actions", "exit_actions", "transitions")
TRANSITION_KEYS = ("event", "condition", "do_action", "to_state")
STATE_TYPES = {"STATE": "STATE", "INITIAL": "INITIAL_STATE", "INITIAL_STATE": "INITIAL_STATE",
               "FINAL": "FINAL_STATE", "FINAL_STATE": "FINAL_STATE"}


def _spec(what: str, spec, keys: tuple[str, ...], required: tuple[str, ...]) -> dict:
    if not isinstance(spec, dict):
        raise ScaffoldError(f"each {what} is an object with {', '.join(keys)}")
    unknown = [k for k in spec if k not in keys]
    if unknown:
        raise ScaffoldError(f"{what} {spec.get('name', '')}: unknown {', '.join(unknown)} (use {', '.join(keys)})".replace("  ", " "))
    missing = [k for k in required if not spec.get(k)]
    if missing:
        raise ScaffoldError(f"{what} {spec.get('name', '')}: needs {', '.join(missing)}".replace("  ", " "))
    return spec


def _attribute(spec: dict) -> str:
    args = {k: v for k, v in spec.items() if k not in ("name", "datatype") and v is not None}
    for k, v in parse_type(spec["datatype"]).items():
        if k != "datatype" and args.get(k, v) != v:
            raise ScaffoldError(f"{k} {args[k]!r} doesn't match datatype {spec['datatype']!r}")
        args[k] = v
    if "boolean_values" in args:
        if len(args["boolean_values"]) != 2:
            raise ScaffoldError("boolean_values needs [true value, false value]")
        args["boolean_values"] = tuple(args["boolean_values"])
    return attribute_xml(spec["name"], **args)


def _actions(tag: str, actions, indent: str) -> list[str]:
    """ENTRY_ACTIONS / EXIT_ACTIONS: each action is a DO_ACTION name (or list of names), or
    {condition, do_action}."""
    if not actions:
        return []
    i2, i3 = indent + "   ", indent + "      "
    out = [f"{indent}<{tag}>"]
    for a in actions if isinstance(actions, list) else [actions]:
        a = a if isinstance(a, dict) else {"do_action": a}
        _spec("action", a, ("condition", "do_action"), ("do_action",))
        out.append(f"{i2}<ACTION>")
        if a.get("condition"):
            out.append(f"{i3}<CONDITION>{_x(a['condition'])}</CONDITION>")
        out += [f"{i3}<DO_ACTION>{_x(_names(a['do_action']))}</DO_ACTION>", f"{i2}</ACTION>"]
    out.append(f"{indent}</{tag}>")
    return out


def _names(v) -> str:
    return ",".join(v) if isinstance(v, list) else str(v)


def states_xml(states: list[dict], indent: str = "   ") -> list[str]:
    """The <STATES> block. The state named {start} is the initial state (text syntax
    `startstate`); other states are STATE unless `type` says FINAL."""
    names = [_spec("state", s, STATE_KEYS, ("name",))["name"] for s in states]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ScaffoldError(f"state {', '.join(dupes)} is listed more than once")
    i1, i2, i3, i4 = (indent + "   " * n for n in range(1, 5))
    out, initial = [f"{indent}<STATES>"], []
    for s in states:
        st = STATE_TYPES.get(str(s.get("type") or ("INITIAL" if s["name"] == "{start}" else "STATE")).upper())
        if not st:
            raise ScaffoldError(f"state {s['name']}: type is STATE, INITIAL or FINAL")
        if st == "INITIAL_STATE":
            initial.append(s["name"])
        out += [f"{i1}<STATE>", f"{i2}<NAME>{_x(s['name'])}</NAME>", f"{i2}<STATE_TYPE>{st}</STATE_TYPE>"]
        out += _actions("ENTRY_ACTIONS", s.get("entry_actions"), i2)
        if s.get("transitions"):
            out.append(f"{i2}<TRANSITIONS>")
            for t in s["transitions"]:
                _spec(f"transition of state {s['name']}:", t, TRANSITION_KEYS, ())
                if not any(t.get(k) for k in TRANSITION_KEYS):
                    raise ScaffoldError(f"state {s['name']}: a transition needs event, condition, do_action or to_state")
                to = t.get("to_state")
                if to and to not in names:
                    raise ScaffoldError(f"state {s['name']}: transition to {to}, which isn't in states")
                if to == "{start}":
                    raise ScaffoldError(f"state {s['name']}: no transition can go to {{start}}")
                out.append(f"{i3}<TRANSITION>")
                for k in TRANSITION_KEYS:  # EVENT, CONDITION, DO_ACTION, TO_STATE
                    if t.get(k):
                        out.append(f"{i4}<{k.upper()}>{_x(_names(t[k]))}</{k.upper()}>")
                out.append(f"{i3}</TRANSITION>")
            out.append(f"{i2}</TRANSITIONS>")
        out += _actions("EXIT_ACTIONS", s.get("exit_actions"), i2)
        out.append(f"{i1}</STATE>")
    if len(initial) != 1:
        raise ScaffoldError("states need exactly one initial state: a state named {start} with a transition to the first real state"
                            + (f" (found {', '.join(initial)})" if initial else ""))
    out.append(f"{indent}</STATES>")
    return out


def _specs(attributes: list[dict] | None, associations: list[dict] | None) -> tuple[list[dict], list[dict]]:
    attrs = [_spec("attribute", a, ATTRIBUTE_KEYS, ("name", "datatype")) for a in attributes or []]
    assocs = [_spec("association", a, ASSOCIATION_KEYS, ("name", "to_entity", "keys")) for a in associations or []]
    for what, items in (("attribute", attrs), ("association", assocs)):
        seen = [i["name"].lower() for i in items]
        dupes = sorted({i["name"] for i in items if seen.count(i["name"].lower()) > 1})
        if dupes:
            raise ScaffoldError(f"{what} {', '.join(dupes)} is listed more than once")
    return attrs, assocs


def _attributes_xml(attrs: list[dict]) -> list[str]:
    out = []
    for a in attrs:
        try:
            out.append(_attribute(a))
        except ScaffoldError as e:
            raise ScaffoldError(f"attribute {a['name']}: {e}") from None
    return out


def _associations_xml(assocs: list[dict], declared: set[str], known_refs: set[str],
                      notes: list[str]) -> tuple[list[str], set[str]]:
    """The associations' XML, with their keys checked: each key is one of `declared`, or 'Attr in
    OtherRef' for a value another of `assocs` brings in without an alias (or one of `known_refs`,
    references the entity already has). Notes values brought in that no attribute holds.
    Returns (XML blocks, the names of the values brought in)."""
    assoc_xml, used = [], set()
    by_name = {a["name"]: a for a in assocs}
    via_ref: set[str] = set()  # unaliased use columns that key another reference (Attr in OtherRef)
    for a in assocs:
        try:
            parsed = [parse_key(k) for k in a["keys"]]
        except ScaffoldError as e:
            raise ScaffoldError(f"association {a['name']}: {e}") from None
        missing = [k for k, ref in parsed if not ref and k not in declared]
        if missing:
            raise ScaffoldError(f"association {a['name']}: key {', '.join(missing)} isn't one of the attributes")
        for k, ref in parsed:
            if not ref:
                continue
            other = by_name.get(ref)
            if not other and ref in known_refs and ref != a["name"]:
                continue
            if not other or other is a:
                raise ScaffoldError(f"association {a['name']}: key {k} in {ref}, but {ref} isn't another of the associations")
            cols, aliases = other.get("use_columns") or [], other.get("use_aliases") or []
            plain = [c for i, c in enumerate(cols) if not (aliases[i] if i < len(aliases) else "")]
            if k not in plain:
                raise ScaffoldError(f"association {a['name']}: key {k} in {ref} needs {ref} to bring in {k} "
                                    "(use_columns, with no alias)")
            via_ref.add(k)
    for a in assocs:
        try:
            use = use_pairs(a.get("use_columns"), a.get("use_aliases"), a.get("use_labels"))
            assoc_xml.append(reference_xml(a["name"], a["to_entity"], a["keys"], a.get("target_keys"), use,
                                           a.get("delete_behaviour"), bool(a.get("parent")), a.get("properties"),
                                           view_reference=bool(a.get("view_reference")),
                                           delete_custom=a.get("delete_custom")))
        except ScaffoldError as e:
            raise ScaffoldError(f"association {a['name']}: {e}") from None
        notes += custom_delete_note(assoc_xml[-1])
        for col, alias, _ in use or []:
            used.add(alias or col)
            keys_other = not alias and col in via_ref
            if (alias or col) not in declared and not keys_other:
                notes.append(f"{a['name']} brings in {alias or col}, but there's no derived attribute of that name to hold it.")
    return assoc_xml, used


def _derived_notes(attrs: list[dict], used: set[str], notes: list[str]) -> None:
    for a in attrs:
        if a.get("derived") and a["name"] not in used and "DB_SQL_IMPLEMENTATION" not in (a.get("properties") or {}):
            notes.append(f"{a['name']} is derived but nothing provides its value: add a use_columns entry on a "
                         "reference, or properties {\"DB_SQL_IMPLEMENTATION\": \"...\"}.")


def entity_xml(
    name: str,
    component: str,
    attributes: list[dict],
    associations: list[dict] | None = None,
    states: list[dict] | None = None,
    kind: str = "normal",
    properties: dict[str, str] | None = None,
    validity: str | None = None,
) -> tuple[str, list[str]]:
    """A whole new Cust entity's XML, in the skill's element order, with the attribute and
    reference rules of attribute_xml / reference_xml. Returns (text, notes)."""
    if not re.fullmatch(r"[A-Z][A-Za-z0-9]*", name or ""):
        raise ScaffoldError(f"name {name!r} must be PascalCase letters and digits, e.g. CExampleThing")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", component or ""):
        raise ScaffoldError("component is the component name, e.g. EXAMPLE")
    kind = (kind or "normal").lower()
    if kind not in ("normal", "lookup"):
        raise ScaffoldError("kind is normal or lookup")
    if validity and validity not in VALIDITIES:
        raise ScaffoldError(f"validity must be one of {', '.join(VALIDITIES)}")
    if not attributes:
        raise ScaffoldError("a new entity needs attributes, starting with its key (flags KMI-L, or K---- for a server-set key)")
    notes: list[str] = []
    attrs, assocs = _specs(attributes, associations)
    attr_xml = _attributes_xml(attrs)
    flags = {a["name"]: parse_flags(a.get("flags") or "A-IU-") for a in attrs}
    if not any(f["IS_PRIMARY_KEY"] for f in flags.values()):
        raise ScaffoldError("a new entity needs a key attribute (flags KMI-L, or K---- for a server-set key; P... for a parent key)")
    assoc_xml, used = _associations_xml(assocs, {a["name"] for a in attrs}, set(), notes)
    _derived_notes(attrs, used, notes)
    if any(f["IS_PARENT_KEY"] for f in flags.values()) and not any(a.get("parent") for a in assocs):
        notes.append("A parent key (flags P...) comes from a parent association: add one with parent=true.")

    cgp = dict(properties or {})
    if kind == "lookup":  # the same lookup properties and validity as scaffold_cust_file kind=lookup
        cgp.setdefault("DB_IMPLEMENTATION", LOOKUP_PROPERTIES["DB_IMPLEMENTATION"])
        cgp.setdefault("DB_OBJVERSION_STYLE", LOOKUP_PROPERTIES["DB_OBJVERSION_STYLE"])
        if any(a["name"] == "SeqNo" for a in attrs):
            cgp.setdefault("DB_SORT_COLUMN", LOOKUP_PROPERTIES["DB_SORT_COLUMN"])
        else:
            notes.append("A lookup usually has SeqNo (NUMBER) for its sort order, with DB_SORT_COLUMN SEQ_NO.")
        validity = validity or "ActiveHiddenBlocked"
    body = _cgp(cgp, "   ") or ["   " + ln for ln in EMPTY_CGP]
    body += [*DIAGRAMS, f"   <NAME>{name}</NAME>", f"   <COMPONENT>{component.upper()}</COMPONENT>", "   <LAYER>Cust</LAYER>"]
    if validity:
        body.append(f"   <VALIDITY>{validity}</VALIDITY>")
    body += ["   <ATTRIBUTES>", *attr_xml, "   </ATTRIBUTES>"]
    if assoc_xml:
        body += ["   <ASSOCIATIONS>", *assoc_xml, "   </ASSOCIATIONS>"]
    if states:
        body += states_xml(states)
        notes.append("Each CONDITION and DO_ACTION name becomes a method to write in the -Cust.plsql (marble-plsql skill).")
    return xml_root("entity", body), notes


def xml_root(kind: str, body: list[str]) -> str:
    root = kind.upper()
    return "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', f'<{root} {XSI} xmlns="{NS[kind]}">', *body, f"</{root}>"])


# --------------------------------------------------------------------------------------
# Adding to an existing -Cust.entity
# --------------------------------------------------------------------------------------


_TAG = re.compile(r"<(/?)([A-Za-z_][\w.-]*)[^>]*?(/?)>")


def _top_level(text: str) -> list[tuple[str, int, int]]:
    """The root's child elements of model XML: (tag, offset of the start of its first line,
    offset of the start of its closing tag's line)."""
    out, depth, cur = [], 0, None
    for m in _TAG.finditer(text):
        closing, tag, empty = m.group(1), m.group(2), m.group(3)
        line = text.rfind("\n", 0, m.start()) + 1
        if closing:
            depth -= 1
            if depth == 1 and cur:
                out.append((cur[0], cur[1], line))
                cur = None
        elif empty:
            if depth == 1:
                out.append((tag, line, line))
        else:
            if depth == 1:
                cur = (tag, line)
            depth += 1
    return out


def _child_names(root: ET.Element | None, parent: str, child: str) -> list[str]:
    if root is None:
        return []
    ns = root.tag[:root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    return [(el.findtext(f"{ns}NAME") or "").strip() for el in root.findall(f"{ns}{parent}/{ns}{child}")]


def _uses(root: ET.Element | None) -> set[str]:
    """Values the entity's references bring in (USE_DEFINITION alias, or column name)."""
    if root is None:
        return set()
    ns = root.tag[:root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    out = set()
    for u in root.iter(f"{ns}USE_DEFINITION"):
        out.add((u.findtext(f"{ns}COLUMN_ALIAS") or u.findtext(f"{ns}COLUMN_NAME") or "").strip())
    return out


ATTRIBUTES_BEFORE = ("ASSOCIATIONS", "STATES", "OBJECT_CONNECTIONS")
ASSOCIATIONS_BEFORE = ("STATES", "OBJECT_CONNECTIONS")
HISTORY_RULE = re.compile(r"^-{6}  -{6}  -+[ \t]*$", re.M)


def _insert_block(text: str, block: str, items: list[str], before: tuple[str, ...]) -> str:
    """Add items to the root's <block> (before its closing tag), or a new <block> before the
    first of `before` (or the root's end)."""
    top = _top_level(text)
    found = [t for t in top if t[0] == block]
    if found:
        at = found[0][2]
        return text[:at] + "\n".join(items) + "\n" + text[at:]
    nxt = [t for t in top if t[0] in before]
    at = nxt[0][1] if nxt else text.rfind("\n", 0, text.rindex("</")) + 1
    return text[:at] + "\n".join([f"   <{block}>", *items, f"   </{block}>"]) + "\n" + text[at:]


def _add_history(text: str, line: str) -> tuple[str, str]:
    """Put a history line on top of the entity's history comment, or start one. Returns
    (text, where it went)."""
    top = _top_level(text)
    comments = [t for t in top if t[0] == "COMMENTS"]
    if comments:
        _, start, end = comments[0]
        m = HISTORY_RULE.search(text, start, end)
        if m:
            at = m.end() + 1
            return text[:at] + _x(line) + "\n" + text[at:], "on top of the history comment"
        at = text.index("\n", start) + 1  # a new first COMMENT
        return text[:at] + "\n".join(_history_comment(line, "      ")) + "\n" + text[at:], "as a new history comment"
    names = [t for t in top if t[0] == "NAME"]
    at = names[0][1]
    block = ["   <COMMENTS>", *_history_comment(line, "      "), "   </COMMENTS>"]
    return text[:at] + "\n".join(block) + "\n" + text[at:], "in a new COMMENTS block"


def _history_comment(line: str, indent: str) -> list[str]:
    i2 = indent + "   "
    return [f"{indent}<COMMENT>", f"{i2}<POSITION>0</POSITION>",
            f"{i2}<COMMENT_TEXT>/*", "Date    Sign    History",
            "------  ------  ---------------------------------------------------------",
            _x(line), "*/", "</COMMENT_TEXT>", f"{i2}<SECTION>top</SECTION>", f"{indent}</COMMENT>"]


def entity_additions(text: str, attributes: list[dict] | None, associations: list[dict] | None,
                     history: str | None = None, sign: str = "", core: str | None = None) -> tuple[str, list[str]]:
    """Add attributes and associations to an existing -Cust.entity's XML (`text`), in the
    skill's element order, with a history line on top of its history comment. `core` is the
    Core entity's XML when the file extends one. The file's line endings are kept.
    Returns (text, notes)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    t = text.replace("\r\n", "\n")
    try:
        root = ET.fromstring(t.lstrip("\ufeff").encode("utf-8"))
    except ET.ParseError as e:
        raise ScaffoldError(f"the file isn't well-formed XML ({e}): fix it first") from None
    croot = ET.fromstring(core.lstrip("\ufeff").encode("utf-8")) if core else None
    attrs, assocs = _specs(attributes, associations)
    if not attrs and not assocs:
        raise ScaffoldError("nothing to add: give attributes and/or associations")
    for what, items, parent, child in (("attribute", attrs, "ATTRIBUTES", "ATTRIBUTE"),
                                       ("association", assocs, "ASSOCIATIONS", "ASSOCIATION")):
        mine = {n.lower() for n in _child_names(root, parent, child)}
        theirs = {n.lower() for n in _child_names(croot, parent, child)}
        for i in items:
            if i["name"].lower() in mine:
                raise ScaffoldError(f"{what} {i['name']} is already in the file")
            if i["name"].lower() in theirs:
                raise ScaffoldError(f"{what} {i['name']} is Core's: list only what you add")
    notes: list[str] = []
    attr_xml = _attributes_xml(attrs)
    existing = set(_child_names(root, "ATTRIBUTES", "ATTRIBUTE")) | set(_child_names(croot, "ATTRIBUTES", "ATTRIBUTE"))
    other_refs = set(_child_names(root, "ASSOCIATIONS", "ASSOCIATION")) | set(_child_names(croot, "ASSOCIATIONS", "ASSOCIATION"))
    assoc_xml, used = _associations_xml(assocs, {a["name"] for a in attrs} | existing, other_refs, notes)
    _derived_notes(attrs, used | _uses(root) | _uses(croot), notes)

    if attr_xml:
        t = _insert_block(t, "ATTRIBUTES", attr_xml, ATTRIBUTES_BEFORE)
    if assoc_xml:
        t = _insert_block(t, "ASSOCIATIONS", assoc_xml, ASSOCIATIONS_BEFORE)
    added = [a["name"] for a in attrs] + [a["name"] for a in assocs]
    what = history or ("Added " + (", ".join(added[:-1]) + " and " + added[-1] if len(added) > 1 else added[0]) + ".")
    line = f"{dt.date.today().strftime('%y%m%d')}  {cdb.sign_column(sign)}{what}"
    t, where = _add_history(t, line)
    notes.insert(0, f"Added {', '.join(added)}; history line {where}.")
    return t.replace("\n", nl), notes


# --------------------------------------------------------------------------------------
# .cdb helpers
# --------------------------------------------------------------------------------------


def _references(models: list[Path]) -> set[str]:
    """The entities the model files' associations (references and parents) point to."""
    out: set[str] = set()
    for m in models:
        try:
            root = ET.parse(m).getroot()
        except (ET.ParseError, OSError):
            continue
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1] == "ASSOCIATION":
                for child in el:
                    if child.tag.rsplit("}", 1)[-1] == "TO_ENTITY" and (child.text or "").strip():
                        out.add(child.text.strip().lower())
    return out


def _parents_first(units: list[dict]) -> tuple[list[dict], list[str]]:
    """The entities ordered so that each comes after the ones among them it references (its
    parent included), otherwise in the order given. Also returns the entities in a cycle."""
    names = {u["name"].lower() for u in units}
    deps = {u["name"].lower(): (u["refs"] & names) - {u["name"].lower()} for u in units}
    placed: list[dict] = []
    seen: set[str] = set()
    left = list(units)
    while left:
        nxt = next((u for u in left if deps[u["name"].lower()] <= seen), None)
        if nxt is None:  # a cycle: keep the rest in the order given
            return placed + left, [u["name"] for u in left]
        placed.append(nxt)
        seen.add(nxt["name"].lower())
        left.remove(nxt)
    return placed, []


def _cdb_history(unit: dict, new: list[cdb.Block]) -> str:
    if not unit["core"]:
        return f"added {', '.join(b.name for b in new)}"
    return ("added " + ", ".join([c.lower() for b in new if b.is_table for c in b.columns]
                                 + [b.name for b in new if not b.is_table]) + f" to {unit['name']}")


# --------------------------------------------------------------------------------------
# PL/SQL signatures
# --------------------------------------------------------------------------------------


@dataclass
class Method:
    name: str
    signature: str  # 'PROCEDURE X (\n   a_ IN ... )' or 'FUNCTION X (...) RETURN T', without IS
    params: list[str]
    is_function: bool
    section: str | None  # template section it sits in, if the file has markers
    line: int
    body: bool = True  # False: declared without a body (the layer above must implement it)


_METHOD = re.compile(r"^(PROCEDURE|FUNCTION)\s+([A-Za-z0-9_]+)\b", re.I | re.M)
_RETURN = re.compile(r"\bRETURN\b", re.I)


def _split_params(text: str) -> list[str]:
    depth, cur, out = 0, "", []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [p.strip().split()[0] for p in out if p.strip()]


def _code(line: str) -> str:
    """A PL/SQL line without its trailing -- comment (a -- inside a string literal stays)."""
    quoted = False
    for i, ch in enumerate(line):
        if ch == "'":
            quoted = not quoted
        elif not quoted and line.startswith("--", i):
            return line[:i]
    return line


def find_methods(text: str, name: str | None, specs: bool = False) -> list[Method]:
    """Declarations (with bodies) of `name` in PL/SQL source; every method when `name` is None.
    With `specs`, declarations without a body (`PROCEDURE X (...);`) too, with body=False."""
    lines = text.splitlines()
    marks = [(i, m.group(1)) for i, ln in enumerate(lines) if (m := re.match(r"^-{20} (.+?) -+\s*$", ln))]
    out = []
    for m in _METHOD.finditer(text):
        if name is not None and m.group(2).lower() != name.lower():
            continue
        start = text.count("\n", 0, m.start())
        sig_lines = []
        body = True
        for ln in lines[start:start + 80]:
            code = _code(ln)  # trailing comments can hold IS, ';' or parentheses
            if re.match(r"^\s*(IS|AS)\b", code, re.I):
                break
            stripped = re.sub(r"\s+(IS|AS)\s*$", "", code, flags=re.I)
            if stripped != code:  # 'RETURN x IS' on one line
                sig_lines.append(stripped.rstrip())
                break
            if code.rstrip().endswith(";"):  # a spec, not a body
                body = False
                sig_lines.append(code.rstrip()[:-1].rstrip())
                break
            sig_lines.append(ln.rstrip())
        if not sig_lines or (not body and not specs):
            continue
        sig = "\n".join(sig_lines)
        code = "\n".join(_code(ln) for ln in sig_lines)
        # parameters sit before the RETURN keyword (any case; not inside a string literal)
        ret = _RETURN.search(re.sub(r"'[^']*'", lambda q: "'" * len(q.group()), code))
        head = code[:ret.start()] if ret else code
        inner = head[head.find("(") + 1: head.rfind(")")] if "(" in head else ""
        section = next((t for i, t in reversed(marks) if i < start), None)
        out.append(Method(m.group(2), sig, _split_params(inner), m.group(1).upper() == "FUNCTION", section, start + 1,
                          body))
    return out


def unimplemented(text: str) -> list[Method]:
    """Methods a generated -Base.plsql declares without a body anywhere in the file: state-machine
    actions and conditions (Enter_<State>___, ...), custom reference checks (Check_<Ref>_Ref___).
    The unit's own .plsql must implement them."""
    found = find_methods(text, None, specs=True)
    bodies = {m.name.lower() for m in found if m.body}
    out: dict[str, Method] = {}
    for m in found:
        if not m.body and m.name.lower() not in bodies:
            out.setdefault(m.name.lower(), m)
    return list(out.values())


def section_for(name: str) -> str:
    if name.endswith("___"):
        return "LU SPECIFIC IMPLEMENTATION METHODS"
    if name.endswith("__"):
        return "LU SPECIFIC PRIVATE METHODS"
    if name.endswith("_"):
        return "LU SPECIFIC PROTECTED METHODS"
    return "LU SPECIFIC PUBLIC METHODS"


def override_stub(m: Method) -> str:
    call = f"super({', '.join(m.params)})"
    body = f"   RETURN {call};" if m.is_function else f"   {call};"
    return "\n".join(["@Override", m.signature, "IS", "BEGIN", body, f"END {m.name};"])


def implementation_stub(m: Method) -> str:
    """A body for a method the generated base declares without one (no @Override: nothing below
    it to call). It copies the base declaration; the generator writes the .apy's declaration
    from this body, so a different parameter mode (Core sometimes takes rec_ IN) generates too."""
    body = "   RETURN NULL;" if m.is_function else "   NULL;"
    return "\n".join([m.signature, "IS", "BEGIN", body, f"END {m.name};"])


@dataclass
class CustomDelete:
    method: str
    check: bool  # the check method; False: the delete method
    behaviour: str  # CUSTOM or CUSTOMLIST
    reference: str
    to_entity: str
    keys: list[str]  # this entity's key attributes, in the target's key order


def custom_delete_methods(xml: str) -> list[CustomDelete]:
    """The methods that CUSTOM/CUSTOMLIST associations name in DELETE_BEHAVIOUR_CUSTOM, from an
    .entity's XML or one <ASSOCIATION> element. They are this entity's methods; the generator
    doesn't declare them."""
    try:
        root = ET.fromstring(xml.lstrip("\ufeff").encode("utf-8"))
    except ET.ParseError:
        return []
    local = lambda e: e.tag.rsplit("}", 1)[-1]  # noqa: E731
    out = []
    for a in root.iter():
        if local(a) != "ASSOCIATION":
            continue
        kids = {local(c): c for c in a}
        db = (getattr(kids.get("DELETE_BEHAVIOUR"), "text", None) or "").strip().upper()
        custom = (getattr(kids.get("DELETE_BEHAVIOUR_CUSTOM"), "text", None) or "").strip()
        if db not in ("CUSTOM", "CUSTOMLIST") or not custom:
            continue
        keys = [(n.text or "").strip() for aa in kids.get("ATTRIBUTES", []) for n in aa if local(n) == "NAME"]
        for meth, check in zip(custom.strip("()").split(","), (True, False)):
            if meth.strip():
                out.append(CustomDelete(meth.strip(), check, db, (getattr(kids.get("NAME"), "text", None) or "").strip(),
                                        (getattr(kids.get("TO_ENTITY"), "text", None) or "").strip(), keys))
    return out


def custom_delete_stub(c: CustomDelete) -> str:
    """A body for a custom delete method. Reference_SYS calls it when a row of the referenced
    entity is deleted, with that row's keys: CUSTOM passes them as one key_list_ string,
    CUSTOMLIST each as its own VARCHAR2 value, in the target's key order (as Core's own
    implementations take them)."""
    params = ["key_list_"] if c.behaviour == "CUSTOM" or not c.keys else [_snake(k) + "_" for k in c.keys]
    w = max(map(len, params))
    sig = f"PROCEDURE {c.method} (\n" + ",\n".join(f"   {p.ljust(w)} IN VARCHAR2" for p in params) + " )"
    return implementation_stub(Method(c.method, sig, params, False, None, 0))


def custom_delete_note(xml: str) -> list[str]:
    """For each CUSTOM/CUSTOMLIST association in `xml`: the methods the -Cust.plsql must have."""
    by_ref: dict[str, list[CustomDelete]] = {}
    for c in custom_delete_methods(xml):
        by_ref.setdefault(c.reference, []).append(c)
    return [f"{ref} has DELETE_BEHAVIOUR {cs[0].behaviour}: write {' and '.join(c.method for c in cs)} in the "
            f"entity's -Cust.plsql (scaffold_cust_file kind=plsql adds stubs once the .entity is saved). "
            f"{'They run' if len(cs) > 1 else 'It runs'} when a {cs[0].to_entity} row is deleted."
            for ref, cs in by_ref.items()]


# --------------------------------------------------------------------------------------
# Scaffold
# --------------------------------------------------------------------------------------


class Scaffold:
    def __init__(self, settings: Settings):
        self.s = settings
        self._core_models: dict[str, Path] | None = None
        self.ref_root = DATA_DIR / "reference"
        self.ref_lock = asyncio.Lock()

    # -- lookups --

    def _models(self) -> dict[str, Path]:
        """'customerorder.entity' -> Core model file. Core is read-only, so cached."""
        if self._core_models is None:
            out: dict[str, Path] = {}
            core = Path(self.s.core) if self.s.core else None
            if core and core.is_dir():
                for comp in core.iterdir():
                    mdir = comp / "model" / comp.name
                    if mdir.is_dir():
                        for f in mdir.iterdir():
                            if f.suffix.lstrip(".") in MODEL_KINDS:
                                out[f.name.lower()] = f
            self._core_models = out
        return self._core_models

    def core_model(self, name: str, kind: str) -> Path | None:
        return self._models().get(f"{name}.{kind}".lower())

    def _component_of(self, model: Path) -> str:
        return model.parent.name.upper()

    def _cust_path(self, comp: str, name: str, ext: str) -> Path:
        c = comp.lower()
        if ext in SOURCE_KINDS:
            return Path(self.s.cust) / c / "source" / c / "database" / f"{name}-Cust.{ext}"
        return Path(self.s.cust) / c / "model" / c / f"{name}-Cust.{ext}"

    def _workspace_component(self, name: str, model_kinds: tuple[str, ...]) -> str | None:
        """The component of a Cust unit from its -Cust model file in the workspace, or None."""
        if not self.s.cust:
            return None
        found = {p.parent.name.upper() for mk in model_kinds
                 for p in Path(self.s.cust).glob(f"*/model/*/{name}-Cust.{mk}")}
        if len(found) > 1:
            raise ScaffoldError(f"{name} has -Cust model files in {', '.join(sorted(found))}: give component")
        return found.pop() if found else None

    def _resolve(self, kind: str, name: str, component: str | None) -> tuple[str, Path | None, str]:
        """(component, Core model the file extends or None, model kind)."""
        model_kind = {"plsql": None, "views": "entity", "storage": "entity", "plsvc": None,
                      "lookup": "entity"}.get(kind, kind)
        core = None
        if model_kind:
            core = self.core_model(name, model_kind)
        else:  # .plsql belongs to an entity or a utility, .plsvc to a projection or a fragment
            for mk in SOURCE_MODELS[kind]:
                core = self.core_model(name, mk)
                if core:
                    model_kind = mk
                    break
        if core:
            comp = self._component_of(core)
            if component and component.upper() != comp:
                raise ScaffoldError(f"{name} is a Core {model_kind} in {comp}, not {component.upper()}")
            return comp, core, model_kind
        if not component:
            component = self._workspace_component(name, SOURCE_MODELS.get(kind, (model_kind,)))
        if not component:
            raise ScaffoldError(
                f"no Core {model_kind or '/'.join(SOURCE_MODELS[kind])} named {name}: for a new Cust unit, give component"
            )
        if not model_kind:  # a new Cust unit: its model file in the workspace says which kind
            model_kind = next((mk for mk in SOURCE_MODELS[kind] if self._cust_path(component, name, mk).is_file()),
                              SOURCE_MODELS[kind][0])
        return component.upper(), None, model_kind

    # -- reference generation (signatures of generated methods) --

    async def _reference_base(self, core_model: Path, name: str, output: str | None = None) -> Path:
        """Generate the Core unit in a private workspace and return one of its generated files
        (by default its -Base.plsql; `output` names another, such as the .cre)."""
        comp = core_model.parent.name
        ws = self.ref_root / "workspace"
        gen = self.ref_root / "build" / "gen" / "db" / comp / "database" / comp / (output or f"{name}-Base.plsql")
        core_root = Path(self.s.core)
        srcs = [core_model] + [
            core_root / comp / "source" / comp / "database" / f"{name}.{e}" for e in ("plsql", "views", "storage")
        ]
        srcs = [p for p in srcs if p.is_file()]
        if gen.is_file() and gen.stat().st_mtime >= max(p.stat().st_mtime for p in srcs):
            return gen
        async with self.ref_lock:
            for p in srcs:
                dest = ws / p.relative_to(core_root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest)
            ss = self.s.solution_set
            core = core_view(core_root, Path(ss))[0] if ss and ss.lower() != "none" else core_root
            client = LspClient(self.s, ws, core)
            await client.start()
            try:
                res = await client.request(GENERATE_REQUEST, [to_uri(ws / core_model.relative_to(core_root)), str(core)], timeout=900)
            except CodegenError as e:
                if _unknown_method(str(e)):
                    raise request_changed(f"the generator doesn't know the request: {e}", self.s.jar) from e
                raise
            finally:
                await client.stop()
            res = check_result(res, self.s.jar)
        files = [from_uri(f) if f.startswith("file:") else Path(f) for f in (res or {}).get("generatedFiles") or []]
        root = os.path.normcase(os.path.realpath(self.ref_root))
        stray = [f for f in files if not os.path.normcase(os.path.realpath(f)).startswith(root)]
        if stray:
            raise ScaffoldError(
                "reference generation wrote outside its own folder (nothing was removed): "
                + ", ".join(str(f) for f in stray[:5])
            )
        if not gen.is_file():
            raise ScaffoldError(f"reference generation of {name} produced no {gen.name}: {str(res)[:300]}")
        return gen

    def _generated_base(self, comp: str, name: str) -> Path:
        """The unit's own generated -Base.plsql (from generating its -Cust model file)."""
        c = comp.lower()
        return self.s.gen_root / "db" / c / "database" / c / f"{name}-Base.plsql"

    async def signature(self, name: str, method: str, comp: str, core_model: Path | None, model_kind: str) -> tuple[Method | None, str]:
        """Find `method` in the layers below Cust. Returns (method, where); when it isn't found,
        `where` is empty or says why (for a new Cust entity: its base isn't generated yet)."""
        core_root = Path(self.s.core)
        sources = []
        if core_model:
            sources.append((core_root / comp.lower() / "source" / comp.lower() / "database" / f"{name}.plsql", "Core"))
        for path, where in sources:
            if path.is_file():
                ms = find_methods(path.read_text("utf-8", errors="replace"), method)
                if ms:
                    return ms[0], f"{where} {path}:{ms[0].line}"
        if core_model and model_kind == "entity":
            base = await self._reference_base(core_model, name)
            ms = find_methods(base.read_text("utf-8", errors="replace"), method)
            if ms:
                return ms[0], f"generated {base.name}:{ms[0].line}"
        if not core_model and model_kind == "entity":
            # A new Cust entity: nothing in Core, so the layer below is its own generated base.
            base, model = self._generated_base(comp, name), self._cust_path(comp, name, "entity")
            if not base.is_file():
                return None, f"{base.name} isn't generated yet: run generate on {model.name} first, then ask again."
            ms = find_methods(base.read_text("utf-8", errors="replace"), method, specs=True)
            ms.sort(key=lambda m: not m.body)
            if ms:
                return ms[0], f"generated {base}:{ms[0].line}"
            if model.is_file() and base.stat().st_mtime < model.stat().st_mtime:
                return None, (f"not in {base.name}, which is older than {model.name}: "
                              f"run generate on {model.name} again, then ask again.")
        return None, ""

    # -- files --

    async def file(self, kind: str, name: str, component: str | None = None, overrides: list[str] | None = None,
                   projection: str | None = None, force_enumeration: bool = False) -> dict:
        kind = kind.lower().strip(".")
        if kind not in KINDS:
            raise ScaffoldError(f"kind must be one of {', '.join(KINDS)}")
        if name.endswith("-Cust"):
            name = name[:-5]
        comp, core, model_kind = self._resolve(kind, name, component)
        notes: list[str] = []
        if (kind == "enumeration" and not core and not force_enumeration and self._prefers_lookups()
                and not self._cust_path(comp, name, "enumeration").is_file()):
            kind = "lookup"
            notes.append("The user prefers lookups (value_lists = \"lookups\"), so this new value list is a lookup "
                         "entity, not an enumeration. For an enumeration anyway (the user asked for one, or there is "
                         "a concrete reason), pass force_enumeration=True.")
        if kind == "lookup":
            core = self.core_model(name, "entity")
            if core:
                raise ScaffoldError(f"{name} is a Core entity ({core}): a lookup is a new Cust entity, so give it another name")
        path = self._cust_path(comp, name, "entity" if kind == "lookup" else kind)
        if kind == "lookup":
            text, more = self._lookup(name, comp)
            notes += more
        elif kind == "entity":
            text = self._entity(name, comp, extends=bool(core))
            notes.append("Add ATTRIBUTES/ASSOCIATIONS with scaffold_attribute / scaffold_reference."
                         + (" List only what you add; scaffold_entity_additions adds several in one call." if core else " A new entity needs a key attribute (flags K...);"
                            " scaffold_entity writes a whole new entity in one call."))
        elif kind == "enumeration":
            text = self._enumeration(name, comp)
            notes.append("Add VALUES: each <VALUE> needs only <NAME>; db and client values default from it.")
        elif kind == "utility":
            text = self._utility(name, comp)
        elif kind == "plsql":
            text, more = await self._plsql(name, comp, core, model_kind, overrides or [], path)
            notes += more
        elif kind == "plsvc":
            unit = f"Fragment:     {name}" if model_kind == "fragment" else f"Logical unit: {name}"
            text = "\n".join([*_history_header(unit, comp, self.s.sign), "", "layer Cust;", "", ""])
            notes.append(f"Implement the {model_kind}'s actions/functions as <Name_In_Words>___ (see the marble-plsql skill).")
        elif kind in ("views", "storage"):
            secs = (["COMMON COLUMN DEFINITIONS", "PUBLIC VIEW DEFINITIONS", "PRIVATE VIEW DEFINITIONS"]
                    if kind == "views" else ["TABLE DEFINITIONS", "OTHER DEFINITIONS"])
            body = []
            for s in secs:
                body += [_plsql_marker(s), ""]
            text = "\n".join([*_history_header(f"Logical unit: {name}", comp, self.s.sign), "", "layer Cust;", "", *body])
        elif kind == "projection":
            text = self._marble("projection", name, comp, core, PROJECTION_SECTIONS, None)
        elif kind == "fragment":
            text = self._marble("fragment", name, comp, core, FRAGMENT_SECTIONS, None)
            notes.append(f"Add `include fragment {name};` to both the client and the projection that use it: each takes "
                         "only its own section (marble-fragment skill).")
        else:  # client
            text = self._marble("client", name, comp, core, CLIENT_SECTIONS, projection)
        if kind in SOURCE_KINDS and not self.s.sign.strip():
            notes.append(SIGN_NOTE)
        exists = path.is_file()
        if exists:
            notes.insert(0, f"{path} already exists: edit it instead of writing this file.")
        companion = None
        if kind in SOURCE_KINDS:
            # The generator only takes Cust source whose unit has a -Cust model file in the
            # workspace (true of every -Cust.plsql in a real 25R1 workspace).
            mk = model_kind
            cpath = self._cust_path(comp, name, mk)
            if not cpath.is_file():
                if mk == "projection":
                    ctext = self._marble("projection", name, comp, core, PROJECTION_SECTIONS, None)
                elif mk == "fragment":
                    ctext = self._marble("fragment", name, comp, core, FRAGMENT_SECTIONS, None)
                elif core is None:  # a new Cust unit: its model file comes first
                    ctext = None
                elif mk == "utility":
                    ctext = self._utility(name, comp)
                else:
                    ctext = self._entity(name, comp, extends=True)
                if ctext:
                    companion = (cpath, ctext)
                    notes.insert(0, f"The generator also needs {cpath.name} in the workspace: write it too (shown below).")
                else:
                    notes.insert(0, f"Create {cpath.name} first (scaffold_cust_file kind={mk}): the generator needs it.")
        notes += self._preference_notes(kind)
        return {"path": path, "text": text, "exists": exists, "notes": notes, "extends": core, "companion": companion}

    async def cdb(self, names: str | list[str], description: str | None = None, component: str | None = None) -> dict:
        """The .cdb for what generating the entities' -Cust.entity files added to the database: the
        whole table for a new Cust entity, only the Cust columns, indexes and sequences for a Core
        one. Reads the generated .cre files, so generate the entities first.

        A feature keeps one .cdb: several entities go in one file, parents first, and when the
        feature's .cdb exists (found by `description`, or for one new Cust entity, the .cdb that
        creates its table) the result extends it instead of starting a new dated file.

        With the user's `cdb = "per_entity"` preference, each entity change gets its own new .cdb
        instead, named for `description` (default the entity), and no feature's .cdb is extended."""
        names = [names] if isinstance(names, str) else list(names)
        names = list(dict.fromkeys(n[:-5] if n.endswith("-Cust") else n for n in names if n.strip()))
        if not names:
            raise ScaffoldError("give the entity, or the entities of the feature")
        per_entity = self._preference_option("cdb") == "per_entity"
        if per_entity and len(names) > 1:
            raise ScaffoldError("the user's cdb preference is one .cdb per entity change: call this once per entity, "
                                "parents first")
        if len(names) > 1 and not (description or "").strip():
            raise ScaffoldError("several entities go in one .cdb named for the feature: give description")
        units = [await self._cdb_unit(n, component) for n in names]
        comps = sorted({u["comp"] for u in units})
        if len(comps) > 1:
            raise ScaffoldError(f"the entities are in different components ({', '.join(comps)}): a .cdb belongs "
                                "to one component, so make one per component")
        comp = comps[0]
        c = comp.lower()
        cust = Path(self.s.cust)
        folder = cust / c / "source" / c / "database"
        done = await asyncio.to_thread(cdb.read_cdbs, cust)
        notes: list[str] = []
        units, cycle = _parents_first(units)
        if cycle:
            notes.append(f"{', '.join(cycle)} reference each other, so they stay in the order given.")
        elif len(units) > 1 and [u["name"] for u in units] != names:
            notes.append(f"Ordered parents before children: {', '.join(u['name'] for u in units)}.")

        target, others = None, []
        if per_entity:  # a new file for this change; only the same file (same date and name) is extended
            own = folder / cdb.file_name(description or names[0], comp)
            target = own if own.is_file() else None
        elif description:
            target, others = cdb.feature_file(folder, description, comp)
        elif not units[0]["core"]:
            target, others = self._home_cdb(units[0], folder, done)
        if not target and not description and not per_entity:
            target, others = cdb.feature_file(folder, names[0], comp)
        if others:
            notes.append(f"Also for this feature: {', '.join(p.name for p in others)}. Extending the newest, "
                         f"{target.name}.")

        groups: list[list[cdb.Block]] = []
        history: list[str] = []
        for u in units:
            notes += u["notes"]
            new, skipped = cdb.changes(u["blocks"], u["base"], done)
            for f, items in skipped.items():
                if not target or f != target.name:
                    notes.append(f"Already in {f}, so left out: {', '.join(items)}.")
            for col, f in cdb.redefined(u["blocks"], u["base"], done):
                notes.append(f"{f} creates {col} with another definition than {u['name']}'s generated .cre. "
                             "Changing an existing column needs care: this tool leaves it as it is.")
            if new:
                groups.append(new)
                history.append(_cdb_history(u, new))
        cres = [u["cre"] for u in units]
        if not groups:
            notes.insert(0, "Nothing to add: the database already gets everything "
                         + ("these entities' generated .cre files have" if len(units) > 1 else "this entity's generated .cre has")
                         + (" beyond Core." if all(u["core"] for u in units) else "."))
            return {"path": None, "text": None, "notes": notes, "cre": cres, "update": False, "where": [], "diff": ""}
        if target:
            raw = target.read_bytes()
            try:
                old = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise ScaffoldError(f"{target} isn't UTF-8, so it can't be extended safely: add the changes by hand") from None
            text, where = cdb.extend(old, groups, history, sign=self.s.sign)
            diff = "".join(difflib.unified_diff(old.replace("\r\n", "\n").splitlines(True),
                                                text.replace("\r\n", "\n").splitlines(True),
                                                target.name, target.name, n=2))
            notes.insert(0, f"{target.name} is this change's .cdb (today, same name): these changes extend it."
                         if per_entity else f"{target.name} is this feature's .cdb: these changes extend it.")
        else:
            path = folder / cdb.file_name(description or names[0], comp)
            text, where, diff = cdb.render([b for g in groups for b in g], path.name, comp, history, sign=self.s.sign), [], ""
        if not self.s.sign.strip():
            notes.append(SIGN_NOTE)
        notes += self._preference_notes("cdb")
        return {"path": target or path, "text": text, "notes": notes, "cre": cres, "update": bool(target),
                "where": where, "diff": diff}

    def _home_cdb(self, unit: dict, folder: Path, done: list[tuple[Path, list]]) -> tuple[Path | None, list[Path]]:
        """For a new Cust entity: the .cdb in its component that creates its table."""
        tables = {b.table for b in unit["blocks"] if b.is_table}
        found = [p for p, blocks in done if p.parent == folder
                 and any(b.is_table and b.table in tables and "ROWVERSION" in b.columns for b in blocks)]
        found.sort(key=cdb._file_date, reverse=True)
        return (found[0], found[1:]) if found else (None, [])

    async def _cdb_unit(self, name: str, component: str | None) -> dict:
        """One entity's generated .cre blocks (and Core's, for a Core entity), for a .cdb."""
        core = self.core_model(name, "entity")
        cust = Path(self.s.cust)
        if core:
            comp = self._component_of(core)
        elif component:
            comp = component.upper()
        else:
            found = sorted(cust.glob(f"*/model/*/{name}-Cust.entity"))
            if not found:
                raise ScaffoldError(f"no {name}-Cust.entity in the workspace and no Core entity {name}: give component, or create the entity first")
            comp = found[0].parent.name.upper()
        model = self._cust_path(comp, name, "entity")
        if not model.is_file():
            raise ScaffoldError(f"{model} doesn't exist: the .cdb comes from generating it, so write and generate it first")
        c = comp.lower()
        cre = self.s.gen_root / "db" / c / "database" / c / f"{name}.cre"
        inputs = [p for p in (model, self._cust_path(comp, name, "storage")) if p.is_file()]
        if not cre.is_file() or cre.stat().st_mtime < max(p.stat().st_mtime for p in inputs):
            raise ScaffoldError(f"{cre.name} is missing or older than {' / '.join(p.name for p in inputs)}: "
                                f"run generate on {model} first, then ask again")
        blocks = cdb.parse(cre.read_text("utf-8", errors="replace"))
        base = None
        notes: list[str] = []
        if core:
            base = cdb.parse((await self._reference_base(core, name, f"{name}.cre")).read_text("utf-8", errors="replace"))
            changed = cdb.changed_from_core(blocks, base)
            if changed:
                notes.append("These Core columns get a different definition from the Cust layer: "
                             + ", ".join(changed) + ". Check that you mean to change them in the database.")
        return {"name": name, "comp": comp, "core": core, "cre": cre, "blocks": blocks, "base": base,
                "notes": notes, "refs": _references([p for p in (model, core) if p])}

    def _prefers_lookups(self) -> bool:
        """The user's value_lists preference is "lookups"."""
        return self._preference_option("value_lists") == "lookups"

    def _preference_option(self, name: str) -> str | None:
        """The named option the user chose for a known preference, if any (as `preferences.parse` normalizes it)."""
        prefs, _ = preferences.parse(self.s.preferences)
        return next((p.option for p in prefs if p.name == name), None)

    def _preference_notes(self, kind: str) -> list[str]:
        """The user's design preferences that go with this file type's skill."""
        prefs, _ = preferences.parse(self.s.preferences)
        return preferences.notes(preferences.for_kind(prefs, kind))

    def missing_model(self, source: Path) -> dict | None:
        """For a -Cust source file whose -Cust model file isn't in the workspace: the file to
        create and, when the unit is in Core, its text. None when the model file exists or the
        path isn't a Cust source file (<comp>/source/<comp>/database/<Name>-Cust.<ext>)."""
        kind = source.suffix.lower().lstrip(".")
        if kind not in SOURCE_MODELS or not source.stem.endswith("-Cust") or source.parent.name.lower() != "database":
            return None
        name, comp = source.stem[:-5], source.parents[1].name
        candidates = [self._cust_path(comp, name, mk) for mk in SOURCE_MODELS[kind]]
        if any(p.is_file() for p in candidates):
            return None
        C = comp.upper()
        for mk, path in zip(SOURCE_MODELS[kind], candidates):
            core = self.core_model(name, mk)
            if core:
                text = {"entity": lambda: self._entity(name, C, extends=True),
                        "utility": lambda: self._utility(name, C),
                        "projection": lambda: self._marble("projection", name, C, core, PROJECTION_SECTIONS, None),
                        "fragment": lambda: self._marble("fragment", name, C, core, FRAGMENT_SECTIONS, None),
                        }.get(mk, lambda: None)()
                return {"path": path, "text": text, "candidates": [path]}
        return {"path": None, "text": None, "candidates": candidates}

    def new_entity(self, name: str, component: str | None, attributes: list[dict], associations: list[dict] | None = None,
                   states: list[dict] | None = None, kind: str = "normal", properties: dict[str, str] | None = None,
                   validity: str | None = None) -> dict:
        """A whole new Cust entity in one go (entity_xml), with its path in the workspace."""
        if name.endswith("-Cust"):
            name = name[:-5]
        if not component:
            raise ScaffoldError("give component: the component the new entity belongs to, e.g. EXAMPLE")
        core = self.core_model(name, "entity")
        if core:
            raise ScaffoldError(f"{name} is a Core entity ({core}): add to it with scaffold_entity_additions, "
                                "listing only what you add")
        text, notes = entity_xml(name, component, attributes, associations, states, kind, properties, validity)
        path = self._cust_path(component.upper(), name, "entity")
        other = [p for p in Path(self.s.cust).glob(f"*/model/*/{name}-Cust.entity") if p != path]
        if other:
            raise ScaffoldError(f"{other[0]} already exists in another component: {name} isn't a new entity")
        exists = path.is_file()
        if exists:
            notes.insert(0, f"{path} already exists: edit it instead (it is never overwritten).")
        notes += ["Next: generate it, then scaffold_cdb for the table script (Cust components don't deploy the .cre)."]
        if (kind or "").lower() == "lookup":
            cols = [_snake(a["name"]).upper() for a in _specs(attributes, [])[0] if not a.get("derived")]
            # Active* validity: a ROWSTATE column. DateInterval: nullable ROWVALIDFROM and ROWVALIDTO
            # instead (a generated .cre and Core's DeliveryControlCode and PcertRegulationCode agree).
            active = not validity or validity.startswith("Active")
            validity_cols = [("ROWSTATE", "'Active'")] if active else [("ROWVALIDFROM", "NULL"), ("ROWVALIDTO", "NULL")]
            notes.append(_seed_note(name, [(c, "...") for c in cols] + [("ROWVERSION", "1")] + validity_cols))
        notes += self._preference_notes("entity")
        return {"path": path, "text": text, "exists": exists, "notes": notes}

    def add_to_entity(self, name: str, attributes: list[dict] | None = None, associations: list[dict] | None = None,
                      history: str | None = None, component: str | None = None) -> dict:
        """The entity's -Cust.entity with attributes and associations added (entity_additions).
        For a Core entity without a -Cust.entity yet, it starts from the minimal Cust file."""
        if name.endswith("-Cust"):
            name = name[:-5]
        core = self.core_model(name, "entity")
        if core:
            comp = self._component_of(core)
            if component and component.upper() != comp:
                raise ScaffoldError(f"{name} is a Core entity in {comp}, not {component.upper()}")
        elif component:
            comp = component.upper()
        else:
            found = sorted(Path(self.s.cust).glob(f"*/model/*/{name}-Cust.entity"))
            if not found:
                raise ScaffoldError(f"no {name}-Cust.entity in the workspace and no Core entity {name}: "
                                    "for a new entity, use scaffold_entity")
            comp = found[0].parent.name.upper()
        path = self._cust_path(comp, name, "entity")
        exists = path.is_file()
        if exists:
            text = path.read_bytes().decode("utf-8")
        elif core:
            text = self._entity(name, comp, extends=True).replace("\n", "\r\n")  # CRLF, as Developer Studio saves it
        else:
            raise ScaffoldError(f"{path} doesn't exist and {name} isn't a Core entity: for a new entity, use scaffold_entity")
        core_text = core.read_text("utf-8", errors="replace") if core else None
        text, notes = entity_additions(text, attributes, associations, history, self.s.sign, core_text)
        if not exists:
            notes.insert(0, f"{path.name} isn't in the workspace yet: it starts as the minimal Cust file for Core {name}.")
        if not self.s.sign.strip():
            notes.append(SIGN_NOTE)
        notes += ["Next: generate it, then scaffold_cdb for new stored columns (Cust components don't deploy the .cre)."]
        notes += self._preference_notes("entity")
        return {"path": path, "text": text, "exists": exists, "notes": notes, "extends": core}

    def _xml_root(self, kind: str, body: list[str]) -> str:
        return xml_root(kind, body)

    def _utility(self, name: str, comp: str) -> str:
        return self._xml_root("utility", [f"   <NAME>{_x(name)}</NAME>", f"   <COMPONENT>{comp}</COMPONENT>", "   <LAYER>Cust</LAYER>"])

    def _entity(self, name: str, comp: str, extends: bool) -> str:
        head = [f"   <NAME>{_x(name)}</NAME>", f"   <COMPONENT>{comp}</COMPONENT>", "   <LAYER>Cust</LAYER>"]
        if extends:
            return self._xml_root("entity", head)
        cgp = ["   " + ln for ln in EMPTY_CGP]
        return self._xml_root("entity", [*cgp, *DIAGRAMS, *head])

    def _lookup(self, name: str, comp: str) -> tuple[str, list[str]]:
        """A new lookup entity: a text key, ClientValue and SeqNo, validity ActiveHiddenBlocked."""
        key = re.sub(r"^C(?=[A-Z])", "", name)  # CExampleColor -> ExampleColor
        text, _ = entity_xml(name, comp, [
            {"name": key, "datatype": "TEXT(10)", "flags": "KMI-L"},
            {"name": "ClientValue", "datatype": "TEXT(35)", "flags": "A-IU-"},
            {"name": "SeqNo", "datatype": "NUMBER", "flags": "A-IU-"},
        ], kind="lookup", properties=LOOKUP_PROPERTIES, validity="ActiveHiddenBlocked")
        return text, [
            f"A lookup entity: {key} is the key (the stored value), ClientValue the text users see, SeqNo the sort "
            f"order. Rename the key or change the lengths as needed. Attributes typed by it are LOOKUP({name}).",
            "Next: generate it, then scaffold_cdb for the table script (Cust components don't deploy the .cre).",
            _seed_note(name, [(_snake(key).upper(), "'FIRST'"), ("CLIENT_VALUE", "'First'"), ("ROWVERSION", "1"),
                              ("SEQ_NO", "10"), ("ROWSTATE", "'Active'")]),
        ]

    def _enumeration(self, name: str, comp: str) -> str:
        cgp = ["   " + ln for ln in EMPTY_CGP]
        return self._xml_root("enumeration",[*cgp, f"   <NAME>{_x(name)}</NAME>", f"   <COMPONENT>{comp}</COMPONENT>",
                                              "   <LAYER>Cust</LAYER>", "   <VALUES>", "   </VALUES>"])

    async def _plsql(self, name: str, comp: str, core: Path | None, model_kind: str, overrides: list[str],
                     path: Path) -> tuple[str, list[str]]:
        notes: list[str] = []
        stubs: dict[str, list[str]] = {}
        existing = path.read_text("utf-8", errors="replace") if path.is_file() else ""
        for meth in overrides:
            already = find_methods(existing, meth) if existing else []
            if already:
                notes.append(f"{meth} is already in {path.name} (line {already[0].line}): change it there.")
                continue
            m, where = await self.signature(name, meth, comp, core, model_kind)
            if not m:
                notes.append(f"{meth}: {where or f'not found in Core or the generated base of {name}; check the name.'}")
                continue
            sec = m.section if m.section in PLSQL_SECTIONS[2:6] else section_for(m.name)
            if m.body:
                stubs.setdefault(sec, []).append(override_stub(m))
                notes.append(f"{meth}: signature copied from {where}.")
            else:
                stubs.setdefault(sec, []).append(implementation_stub(m))
                notes.append(f"{meth}: declared without a body in {where}, so {path.name} implements it "
                             "(no @Override): fill in the stub.")
        if not core and model_kind == "entity":
            notes += self._required_bodies(name, comp, existing, overrides, path, stubs)
        if model_kind == "entity":
            notes += self._custom_delete_bodies(name, comp, core, existing, path, stubs)
        body = []
        for sec in PLSQL_SECTIONS:
            body += [_plsql_marker(sec), ""]
            for stub in stubs.get(sec, []):
                body += [stub, "", ""]
            body.append("")
        text = "\n".join([*_history_header(f"Logical unit: {name}", comp, self.s.sign), "", "layer Cust;", "", *body]).rstrip() + "\n"
        if existing and stubs:
            notes.insert(0, "The file exists: paste only the stubs into the matching sections.")
        return text, notes

    def _required_bodies(self, name: str, comp: str, existing: str, overrides: list[str], path: Path,
                         stubs: dict[str, list[str]]) -> list[str]:
        """For a new Cust entity: stubs for the methods its generated base declares without a body
        (state-machine actions and conditions, custom reference checks). Its -Cust.plsql must
        implement them, or the package body doesn't compile."""
        base = self._generated_base(comp, name)
        if not base.is_file():
            if overrides:  # each override's note already says to generate first
                return []
            return [f"{base.name} isn't generated yet: once {name}-Cust.entity generates, scaffold again to get "
                    "stubs for the methods the generator declares without a body (state-machine actions, "
                    "custom reference checks), which this file must implement."]
        asked = {o.lower() for o in overrides}
        todo = [m for m in unimplemented(base.read_text("utf-8", errors="replace"))
                if m.name.lower() not in asked and not (existing and find_methods(existing, m.name))]
        for m in todo:
            stubs.setdefault(section_for(m.name), []).append(implementation_stub(m))
        if not todo:
            return []
        return [f"{base.name} declares {', '.join(m.name for m in todo)} without a body, so {path.name} must "
                "implement them (no @Override): stubs added, fill them in."]

    def _custom_delete_bodies(self, name: str, comp: str, core: Path | None, existing: str, path: Path,
                              stubs: dict[str, list[str]]) -> list[str]:
        """Stubs for the check and delete methods the entity's -Cust.entity names in
        DELETE_BEHAVIOUR_CUSTOM, when neither this file nor Core's .plsql has them. The generator
        doesn't declare them, so nothing else asks for them."""
        model = self._cust_path(comp, name, "entity")
        if not model.is_file():
            return []
        have = existing
        if core:
            src = Path(self.s.core) / comp.lower() / "source" / comp.lower() / "database" / f"{name}.plsql"
            if src.is_file():
                have += "\n" + src.read_text("utf-8", errors="replace")
        have += "\n" + "\n".join(s for ss in stubs.values() for s in ss)
        todo: list[CustomDelete] = []
        for c in custom_delete_methods(model.read_text("utf-8", errors="replace")):
            if c.method.lower() in {t.method.lower() for t in todo} or find_methods(have, c.method):
                continue
            todo.append(c)
            stubs.setdefault(section_for(c.method), []).append(custom_delete_stub(c))
        if not todo:
            return []
        return [f"{model.name} names {', '.join(c.method for c in todo)} in DELETE_BEHAVIOUR_CUSTOM, so {path.name} "
                "must implement them: stubs added. They run when a referenced row is deleted, with its keys; the check "
                "method raises an error to stop the delete."]

    def _marble(self, kind: str, name: str, comp: str, core: Path | None, sections: list[str], projection: str | None) -> str:
        desc = "Put some useful description here ..."
        if core:
            m = re.search(r'^description\s+"(.*)";', core.read_text("utf-8", errors="replace"), re.M)
            if m:
                desc = m.group(1)
        head = [f"{kind} {name};", f"component {comp};", "layer Cust;"]
        if kind == "client" and not core:
            head.append(f"projection {projection or name + 'Handling'};")
        head.append(f'description "{desc}";')
        if kind == "projection" and not core:
            head.append("category Users;")
        body = []
        for s in sections:
            body += [_divider(s), "", ""]
        return "\n".join([*head, "", "", *body]).rstrip() + "\n"

    def write(self, path: Path, text: str) -> None:
        """Write a new Cust file the way Developer Studio does: UTF-8, no BOM, CRLF."""
        if path.exists():
            raise ScaffoldError(f"{path} already exists; not overwritten")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    def extend(self, path: Path, text: str) -> None:
        """Replace an existing file with its extended text (as `scaffold.cdb` returns it: the
        file's own line endings and encoding kept)."""
        if not path.is_file():
            raise ScaffoldError(f"{path} doesn't exist")
        path.write_bytes(text.encode("utf-8"))
