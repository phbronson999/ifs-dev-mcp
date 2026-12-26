"""ifs-dev-mcp: help an agent write IFS Cloud Cust-layer code.

Backends:
- IFS's code generator JAR: real IFS syntax diagnostics and the same generated output
  Developer Studio produces.
- ifsdep-ai (ifs-dependency-map): how Core and Cust code connect.
- The documentation vault: notes and the agent skills, which are the authoritative guidance.
"""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import __version__, config, preferences, prompts
from .codegen import Codegen, version_report
from .depmap import Depmap, DepmapError
from .docs import Docs
from .examples import Examples, ExamplesError
from .scaffold import Scaffold, ScaffoldError, attribute_xml, custom_delete_note, reference_xml, use_pairs
from .stdio import run_stdio

settings = config.load()
codegen = Codegen(settings)
depmap = Depmap(settings)
docs = Docs(settings)
examples = Examples(settings)
scaffold = Scaffold(settings)

INSTRUCTIONS = f"""\
Tools for writing IFS Cloud customization (Cust layer) code: .entity, .enumeration, .utility,
.plsql, .views, .storage, .projection, .plsvc, .client, .fragment and the rest.

Guidance comes from the documentation vault's skills, not from general knowledge of IFS.
Read the matching skill (read_skill) before writing a file of that kind. The skills were
checked against IFS Core code and are kept up to date. Available skills:
{docs.skills_summary()}

How to work:
1. Look up before writing. Use `unit`, `find`, `callers`, `trace` to see what exists in
   Core and Cust (Core is never edited; changes go in -Cust files). Use search_docs /
   read_doc for syntax and patterns, and `find_examples` to see a construct used in real
   Cust and Core files (copy the pattern, not proprietary code).
2. Write or edit the Cust file in the workspace ({settings.cust}). Start new files from
   `scaffold_cust_file`, a whole new entity from `scaffold_entity`, attributes and
   references added to an entity from `scaffold_entity_additions`, and model XML from
   `scaffold_attribute` / `scaffold_reference`.
3. Run `validate` on it: IFS's own parser, syntax errors with line numbers. (`generate`
   also does this for .plsql/.plsvc/.views/.storage and stops if it finds errors.) For an
   .entity it also reports key attributes marked public, which fail only on deploy.
4. Run `generate` (or `generate_diff`) on it: the files Developer Studio would produce
   (.api/.apy/.views/.storage, projection and client metadata). Semantic errors such as an
   unknown reference appear here as ERROR lines. Read the generated code with
   `read_generated` to confirm the result is what you meant.
5. Never deploy to a database. The developer deploys from Developer Studio.

For common tasks, the server's prompts (add-cust-attribute, new-cust-entity,
extend-enumeration, override-plsql-method, add-cust-view-columns,
override-projection-entity, new-client-page) give the steps in order.

Generation mode: {settings.gen_mode}. {"Output goes to a shadow copy of the workspace, not Developer Studio's build/gen. Use compare_with_devstudio to check it against Developer Studio's output." if settings.gen_mode == "shadow" else "Output goes to the project's real build/gen, like Developer Studio."}
"""

PREFERENCES, PREFERENCE_PROBLEMS = preferences.parse(settings.preferences)
if PREFERENCES:
    INSTRUCTIONS += "\n" + preferences.instructions_section(PREFERENCES)


@asynccontextmanager
async def lifespan(_app):
    try:
        yield {}
    finally:
        await depmap.close()
        await codegen.close()


mcp = MCPServer("ifs-dev-mcp", version=__version__, instructions=INSTRUCTIONS, lifespan=lifespan)


def _abs(path: str) -> str:
    """Accept a path relative to the Cust workspace as well as an absolute one."""
    p = Path(path)
    return str(p if p.is_absolute() else Path(settings.cust) / p)


# ---------------------------------------------------------------------------------------
# Code generator
# ---------------------------------------------------------------------------------------


@mcp.tool()
async def validate(paths: list[str]) -> str:
    """Check IFS model files with IFS's own parser (the code generator in Developer Studio).

    Works for every IFS file type in the Cust workspace. Returns `path:line:col: severity:
    message` lines. Only syntax is checked here, plus one model rule the generator lets through:
    in an .entity, a key attribute (IS_PRIMARY_KEY or IS_PARENT_KEY 1) marked IS_PUBLIC 1 is
    an error, because the .api then fails to compile on deploy (PLS-00410). Run `generate` to
    catch semantic errors such as references to entities that don't exist. Paths may be
    absolute or relative to the Cust workspace.
    """
    return await codegen.validate([_abs(p) for p in paths])


@mcp.tool()
async def generate(path: str, log_lines: int = 0) -> str:
    """Run IFS code generation for one model file, exactly as Developer Studio does.

    Returns the generated files (paths relative to the build/gen folder, with sizes) and any
    ERROR/WARNING lines from the generator. ERROR lines are real problems (for example a
    referenced model file that can't be found). Set log_lines to also see the tail of the
    generator log. Read the output with `read_generated`.

    .plsql, .plsvc, .views and .storage files are syntax-checked first, because the generator
    merges PL/SQL without checking it. If that check finds errors, nothing is generated.
    A -Cust source file also needs its -Cust model file in the workspace; if it's missing,
    nothing is generated and the reply names the file (with its text for a Core unit).
    For .plsql and .plsvc files that fail to generate, the reply also lists every
    @Override/@Overtake the dependency map finds no base method for, because the generator
    itself stops at the first one.
    """
    p = _abs(path)
    return await _missing_model(p) or await _with_override_check(p, codegen.generate(p, log_lines))


@mcp.tool()
async def generate_diff(path: str, context: int = 3, max_lines: int = 600) -> str:
    """Generate one model file and show a unified diff of what changed in the generated code.

    Use after editing a Cust file to see exactly what the edit does to the generated
    PL/SQL API, views, storage and metadata.
    """
    p = _abs(path)
    return await _missing_model(p) or await _with_override_check(p, codegen.generate_diff(p, context, max_lines))


async def _with_override_check(path: str, generation) -> str:
    """Run generation, and for PL/SQL the dependency map's OVERRIDE_NO_BASE check at the same
    time. The check never blocks generation. Its report is shown only when generation fails:
    the generator stops at the first bad override, and if it succeeds, the dependency map
    missed a base."""
    if Path(path).suffix.lower() not in (".plsql", ".plsvc"):
        return await generation

    async def check() -> str:
        try:
            return await depmap.bad_overrides(path)
        except (DepmapError, OSError):  # no dependency map configured: the generator still checks
            return ""

    report, out = await asyncio.gather(check(), generation)
    clean = out.startswith("Generated ") and not out.startswith("Generated 0 ") and "\nErrors:" not in out
    return f"{report}\n\n{out}" if report and not clean else out


async def _missing_model(path: str) -> str | None:
    """The generator rejects a -Cust source file without its -Cust model file with only "No valid
    file to generate code for was found". Say which file is missing instead."""
    m = await asyncio.to_thread(scaffold.missing_model, Path(path))
    if not m:
        return None
    src = Path(path).name
    if m["text"]:
        return (f"Not generated: {src} needs {m['path'].name} in the workspace, and it isn't there. "
                f"Write it to {m['path']} (or use scaffold_cust_file with write=True), then generate again:\n\n"
                + m["text"])
    names = " or ".join(p.name for p in m["candidates"])
    return (f"Not generated: {src} needs its model file ({names}) in the workspace, and there isn't one. "
            "Create it first (scaffold_cust_file; for a new Cust unit give component), then generate again.")


@mcp.tool()
def read_generated(path: str, start_line: int = 1, max_lines: int = 400, grep: str | None = None) -> str:
    """Read a generated file from build/gen.

    `path` is relative to build/gen (as `generate` lists it) or absolute. Generated files are
    large; use start_line/max_lines to page, or `grep` (case-insensitive substring) to list
    only matching lines with their line numbers.
    """
    root = settings.gen_root.resolve()
    p = Path(path)
    p = (p if p.is_absolute() else root / p).resolve()
    if not p.is_relative_to(root):
        return f"Only files under {root} can be read here."
    if not p.is_file():
        return f"Not found: {p}"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    if grep:
        g = grep.lower()
        hits = [f"{i}: {ln}" for i, ln in enumerate(lines, 1) if g in ln.lower()]
        return f"{len(hits)} matching line(s) in {p.name} ({len(lines)} lines)\n" + "\n".join(hits[:max_lines])
    start = max(1, start_line)
    chunk = lines[start - 1:start - 1 + max_lines]
    end = start + len(chunk) - 1
    head = f"{p.name}: lines {start}-{end} of {len(lines)}"
    return head + "\n" + "\n".join(f"{i}: {ln}" for i, ln in enumerate(chunk, start))


@mcp.tool()
def compare_with_devstudio(path: str | None = None, max_lines: int = 300) -> str:
    """Shadow mode only: diff the files we generated against Developer Studio's own build/gen.

    Used while validating this tool. Give a model file path to compare only its outputs, or
    nothing to compare everything generated this session. The 'Built by' header is ignored.
    """
    return codegen.compare_with_devstudio(max_lines, _abs(path) if path else None)


# ---------------------------------------------------------------------------------------
# Dependency map (ifsdep-ai)
# ---------------------------------------------------------------------------------------

_NAME_HELP = (
    "`name` is `Unit.Object` (`Customer_Order_API.New__`, `CustomerOrderHandling.ReleaseCommand`), "
    "a unit (`Customer_Order_API`, `ShopOrderHandling`), an object (`New__`) or a table/view "
    "(`CUSTOMER_ORDER_TAB`). Case doesn't matter; with no exact match it lists names that contain it."
)

_DESCS = {
    "find": "Where is X defined, in which layer (Core/Cust), and what overrides it.",
    "callers": "What links to X: calls, includes, binds, reads. Resolves IFS layering and generated methods.",
    "callees": "What X links to. callees <Client>.<Command> with depth 3 follows a client command to the database.",
    "impact": "What changing X would affect.",
    "unit": "All files of a unit across Core and Cust, and what Cust adds or overrides. Start here.",
}


def _desc(name: str) -> str:
    return _DESCS[name] + " " + _NAME_HELP


@mcp.tool(description=_desc('find'))
async def find(name: str, limit: int | None = None) -> str:
    """Where is X defined, in which layer (Core/Cust), and what overrides it."""
    return await depmap.query("find", name, limit=limit)


@mcp.tool(description=_desc('callers'))
async def callers(name: str, depth: int | None = None, limit: int | None = None) -> str:
    """What links to X: calls, includes, binds, reads. Resolves IFS layering and generated methods."""
    return await depmap.query("callers", name, depth, limit)


@mcp.tool(description=_desc('callees'))
async def callees(name: str, depth: int | None = None, limit: int | None = None) -> str:
    """What X links to. `callees <Client>.<Command> --depth 3` follows a client command to the database."""
    return await depmap.query("callees", name, depth, limit)


@mcp.tool(description=_desc('impact'))
async def impact(name: str, depth: int | None = None, limit: int | None = None) -> str:
    """What changing X would affect."""
    return await depmap.query("impact", name, depth, limit)


@mcp.tool(description=_desc('unit'))
async def unit(name: str, limit: int | None = None) -> str:
    """All files of a unit across Core and Cust, and what Cust adds or overrides. Start here."""
    return await depmap.query("unit", name, limit=limit)


@mcp.tool()
async def trace(name: str, limit: int | None = None) -> str:
    """What a PL/SQL method does, in order and by branch, and where each call goes. `name` is `Package_API.Method`."""
    return await depmap.query("trace", name, limit=limit)


@mcp.tool()
async def findings(
    file: str | None = None,
    unit: str | None = None,
    rule: str | None = None,
    include_core: bool = False,
    limit: int | None = None,
    wait: bool = True,
) -> str:
    """Known problems the dependency map's rules found. Filter by part of a file path, unit, or rule.

    Lists findings that involve Cust code. include_core=True adds findings that involve only Core.

    Run it on files you changed: for example CONNECTION_MISSING and DYNAMIC_NOT_GUARDED check
    calls against deploy.ini. After Cust files change, the index is rebuilt in the background
    (about 20 seconds); with wait=True (the default) this waits for it so the results include
    your changes. Other dependency tools answer from the previous index meanwhile, with a note.
    """
    return await depmap.findings(file, unit, rule, include_core, limit, wait)


@mcp.tool()
async def status() -> str:
    """Configuration, the IFS extension and code generator versions (with a warning when they
    aren't the tested ones), and whether the dependency index is current."""
    lines = [
        f"ifs-dev-mcp {__version__}",
        f"gen_mode: {settings.gen_mode}",
        f"Cust workspace: {settings.cust}",
        f"Core: {settings.core}",
        f"generator workspace: {settings.gen_workspace}",
        f"build/gen: {settings.gen_root}",
        f"java: {settings.java}",
        f"JAR: {settings.jar}",
        f"docs: {settings.docs}",
        settings.sign_status(),
    ]
    if PREFERENCES:
        lines.append(f"preferences: {', '.join(p.name for p in PREFERENCES)}")
    problems = settings.problems() + PREFERENCE_PROBLEMS
    if problems:
        lines += ["Problems:"] + [f"  {p}" for p in problems]
    lines += version_report(settings.jar)
    try:
        v = await codegen.version()
        lines.append(f"code generator: version {v['version']}, target {v['target']}")
        if v["excluded"]:
            lines.append(
                f"Core seen by the generator: {v['core']} (solution set {settings.solution_set} "
                f"leaves out {len(v['excluded'])} components)"
            )
        else:
            lines.append(f"Core seen by the generator: {v['core']} (all components)")
    except Exception as e:  # noqa: BLE001
        lines.append(f"code generator: not available ({e})")
    try:
        lines += ["dependency index:", await depmap.status()]
    except Exception as e:  # noqa: BLE001
        lines.append(f"dependency index: not available ({e})")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------
# Scaffolding
# ---------------------------------------------------------------------------------------


@mcp.tool()
async def scaffold_cust_file(
    kind: str,
    name: str,
    component: str | None = None,
    overrides: list[str] | None = None,
    projection: str | None = None,
    write: bool = False,
    force_enumeration: bool = False,
) -> str:
    """Start a Cust file correctly: the right path, header, layer, sections and XML shape.

    `kind`: entity, enumeration, lookup, utility, plsql, plsvc, views, storage, projection,
    client or fragment. A fragment gets the FRAGMENTS, CLIENT FRAGMENTS and PROJECTION
    FRAGMENTS sections; a plsvc belongs to the projection or fragment of that name (its
    -Cust model file is offered alongside when missing). lookup is a new lookup entity (a user-editable value list): a text key,
    ClientValue and SeqNo, validity ActiveHiddenBlocked, with a note on seeding its values
    in a .ins. The validity columns (ROWSTATE, or ROWVALIDFROM and ROWVALIDTO for
    DateInterval) are generated from the validity; never declare them as attributes. When the user's value_lists preference is "lookups", kind=enumeration for a
    new Cust enumeration writes a lookup instead; pass force_enumeration=True only when the
    user asked for an enumeration or there is a concrete reason for one.
    `name`: the unit (CustomerOrder, CExampleThing), without -Cust. If Core has a unit of that
    name, the file extends it (component comes from Core); for a Cust unit whose -Cust model
    file is already in the workspace, component comes from that file; otherwise give
    `component` for a new Cust unit. For plsql, `overrides` lists methods to override (e.g. Check_Insert___,
    Insert___): each stub copies the exact signature from the layer below (Core source, or
    IFS's generated base, which may take a few seconds to produce the first time) with
    @Override and super(...), placed in the right section. For a new Cust entity the layer
    below is its own generated base, so generate its -Cust.entity first; the stub also
    includes bodies (no @Override) for every method that base declares without one
    (state-machine actions and conditions, custom reference checks), which the -Cust.plsql
    must implement. For an entity, it also stubs the check and delete methods its
    -Cust.entity names in DELETE_BEHAVIOUR_CUSTOM (CUSTOM/CUSTOMLIST references) that neither
    the file nor Core has. `projection` names the projection
    of a new client. With write=True the file is written to the Cust workspace (CRLF, no
    BOM) if it doesn't exist yet; otherwise the content is returned for you to write. History
    lines are signed with the `sign` setting (the placeholder SIGN when it isn't set).
    Always validate and generate the result. The notes include the user's design
    preferences for that file type (for example fragments over more projections and clients).
    """
    try:
        r = await scaffold.file(kind, name, component, overrides, projection, force_enumeration)
        comp_text = ""
        if r["companion"]:
            cpath, ctext = r["companion"]
            if write:
                await asyncio.to_thread(scaffold.write, cpath, ctext)
                comp_text = f"\n\nWrote {cpath}:\n{ctext}"
            else:
                comp_text = f"\n\nAlso write {cpath}:\n{ctext}"
        if write and not r["exists"]:
            await asyncio.to_thread(scaffold.write, r["path"], r["text"])
            head = f"Wrote {r['path']}"
        else:
            head = f"File: {r['path']}" + (" (exists)" if r["exists"] else " (not written; write it there)")
    except ScaffoldError as e:
        return f"scaffold_cust_file: {e}"
    ext = f"Extends Core {r['extends']}" if r["extends"] else "New Cust unit"
    notes = "\n".join(f"- {n}" for n in r["notes"])
    return f"{head}\n{ext}\n{notes}\n\n{r['text']}{comp_text}"


@mcp.tool()
async def scaffold_cdb(
    entity: str | None = None,
    description: str | None = None,
    component: str | None = None,
    write: bool = False,
    entities: list[str] | None = None,
) -> str:
    """The .cdb database change script for a feature's Cust entities. Cust components don't
    deploy the generated .cre, so new tables and new columns on Core tables only reach the
    database this way.

    One .cdb per feature is the norm: give the feature's entities in `entities` (or one in
    `entity`), without -Cust, and `description`, the feature name, which names the file
    (<MMDDYY>_<Description>_<Component>.cdb; required with several entities, default the entity
    name). Write and `generate` each -Cust.entity (and -Cust.storage, if any) first: the script is
    built from the generated .cre files. For a Core entity it has only what the Cust layer adds
    (columns, indexes, sequences; Core's own table is generated separately to compare); for a new
    Cust entity, the whole table. Each table is followed by its indexes and sequences, parents
    before children, with one history line per entity. Anything an existing .cdb in the
    workspace already creates is left out.

    A feature keeps its .cdb for good: when the feature's .cdb exists (any date, found by
    `description`; without one, for a new Cust entity, the .cdb that creates its table), the
    result extends it instead of starting a new file. New columns go into the table's own
    Create_Or_Replace_Table block, new tables at the end, and a new history line on top. Give
    `component` only for a new Cust entity that isn't in the workspace yet. With write=True a new
    file is written, or the feature's .cdb is updated in place; otherwise the content (or, for an
    existing .cdb, the changes as a diff) is returned. History lines are signed with the `sign`
    setting (the placeholder SIGN when it isn't set). See the marble-views-storage skill.

    With the user's `cdb = "per_entity"` preference, each entity change gets a new .cdb instead,
    named for `description` (default the entity name), one entity per call, and no feature's
    .cdb is extended (only the same change's file from the same day).
    """
    names = ([entity] if entity else []) + list(entities or [])
    try:
        r = await scaffold.cdb(names, description, component)
        notes = "\n".join(f"- {n}" for n in r["notes"])
        cres = ", ".join(str(p) for p in r["cre"])
        if not r["text"]:
            return f"No .cdb needed (from {cres}).\n{notes}"
        if r["update"]:
            if write:
                await asyncio.to_thread(scaffold.extend, r["path"], r["text"])
                head = f"Updated {r['path']}"
            else:
                head = f"File: {r['path']} (exists; not changed: apply the diff, or call again with write=True)"
            where = "\n".join(f"- {w}" for w in r["where"])
            return f"{head}\nFrom {cres}\n{notes}\nChanges:\n{where}\n\n{r['diff']}"
        if write and not r["path"].exists():
            await asyncio.to_thread(scaffold.write, r["path"], r["text"])
            head = f"Wrote {r['path']}"
        else:
            head = f"File: {r['path']}" + (" (exists)" if r["path"].exists() else " (not written; write it there)")
    except ScaffoldError as e:
        return f"scaffold_cdb: {e}"
    return f"{head}\nFrom {cres}\n{notes}\n\n{r['text']}"


@mcp.tool()
def scaffold_attribute(
    name: str,
    datatype: str,
    flags: str = "A-IU-",
    length: int | None = None,
    precision: int | None = None,
    format: str | None = None,
    enumeration: str | None = None,
    boolean_values: list[str] | None = None,
    derived: bool = False,
    public: bool | None = None,
    properties: dict[str, str] | None = None,
) -> str:
    """One <ATTRIBUTE> element for an .entity file, with every element in the order the
    generator expects. Paste it inside <ATTRIBUTES>.

    `flags` is the text syntax's control-flag string: K/P/A (key, parent key, attribute),
    M (mandatory), I (user may give it on insert), U (updatable) or N (fill in once), L (in
    the LOV), '-' for no. Examples: KMI-L (key), AMIUL, A-IUL, A-IN-, A---- (server sets it).
    `datatype`: TEXT (needs length), NUMBER, DATE, TIMESTAMP, ENUMERATION or LOOKUP (need
    enumeration), BOOLEAN (needs boolean_values [true, false]), INTEGER, LONG_TEXT, ...
    `derived` for a value brought in by a reference (USE_DEFINITION) or computed in SQL
    (properties {"DB_SQL_IMPLEMENTATION": "..."}). `properties` are code generation
    properties in UPPER_SNAKE, e.g. {"LABEL_TEXT": "Delivery Note"}. `public` defaults to
    true, and to false for keys (keys are never public). format LIST (an ENUMERATION or
    LOOKUP holding several values) adds DB_TABLE_COLUMN_DECLARE_TYPE VARCHAR2(4000) unless
    `properties` set it.
    """
    try:
        bv = tuple(boolean_values) if boolean_values else None
        if bv and len(bv) != 2:
            return "scaffold_attribute: boolean_values needs [true value, false value]"
        return attribute_xml(name, datatype, flags, length, precision, format, enumeration, bv, derived, public, properties)
    except ScaffoldError as e:
        return f"scaffold_attribute: {e}"


@mcp.tool()
def scaffold_reference(
    name: str,
    to_entity: str,
    keys: list[str],
    target_keys: list[str] | None = None,
    use_columns: list[str] | None = None,
    use_aliases: list[str] | None = None,
    use_labels: list[str] | None = None,
    delete_behaviour: str | None = None,
    delete_custom: list[str] | None = None,
    parent: bool = False,
    view_reference: bool = False,
    properties: dict[str, str] | None = None,
) -> str:
    """One <ASSOCIATION> element (a reference) for an .entity file. Paste it inside
    <ASSOCIATIONS>.

    `name` ends in Ref. `keys` are this entity's attributes, in the target entity's key order;
    write a key as 'Attr in OtherRef' (REFERENCE_ALIAS) when another reference of this entity
    brings the value in (that reference's use_columns entry must have no alias). Give
    `target_keys` only when the target's key names differ (writes DB_REFERENCE_KEYS).
    `use_columns` brings in target attributes (USE_DEFINITION); `use_aliases` renames them and
    `use_labels` labels them (NAME_OF_LABEL), one entry per column (empty string for none).
    Each brought-in value needs a derived attribute with that name, unless it keys another
    reference. `delete_behaviour`: NOCHECK, CASCADE, CUSTOM, CUSTOMLIST, or omit for
    restricted. CUSTOM and CUSTOMLIST need `delete_custom` [check method, delete method]
    (DELETE_BEHAVIOUR_CUSTOM; either may be empty, not both; a name ending in `___` is refused,
    the methods must be public package methods), methods of this entity's .plsql
    that take the deleted target row's keys: CUSTOM as one key_list_ IN VARCHAR2, CUSTOMLIST
    one VARCHAR2 per key (scaffold_cust_file kind=plsql stubs them). `view_reference` for a
    `viewreference` (IS_VIEW_REFERENCE 1).
    `properties`, e.g. {"DYNAMIC_COMPONENT_REFERENCE": "EXAMPLE"} when the target is in an
    optional component.
    """
    try:
        use = use_pairs(use_columns, use_aliases, use_labels)
        x = reference_xml(name, to_entity, keys, target_keys, use, delete_behaviour, parent, properties,
                          view_reference=view_reference, delete_custom=delete_custom)
        notes = "".join(f"- {n}\n" for n in custom_delete_note(x))
        return f"{notes}\n{x}" if notes else x
    except ScaffoldError as e:
        return f"scaffold_reference: {e}"


@mcp.tool()
async def scaffold_entity(
    name: str,
    component: str,
    attributes: list[dict],
    associations: list[dict] | None = None,
    states: list[dict] | None = None,
    kind: str = "normal",
    properties: dict[str, str] | None = None,
    validity: str | None = None,
    write: bool = False,
) -> str:
    """A whole new Cust entity in one call: the complete -Cust.entity XML in the generator's
    element order, with the same rules as scaffold_attribute / scaffold_reference. To add to a
    Core entity or an existing -Cust.entity, use scaffold_entity_additions instead.

    `name`: the new entity (CExampleThing); `component`: its component (EXAMPLE). `kind`:
    normal, or lookup (attributes typed by it are LOOKUP(<name>)): adds the lookup properties
    and validity scaffold_cust_file kind=lookup writes (DB_IMPLEMENTATION lookup,
    DB_OBJVERSION_STYLE number, DB_SORT_COLUMN SEQ_NO with a SeqNo attribute, validity
    ActiveHiddenBlocked unless given) and a note on seeding its values in a .ins. `properties`: entity-level code generation properties in UPPER_SNAKE.
    `validity`: ActiveHiddenBlocked, ActiveBlocked, ActiveHidden or DateInterval. The validity columns (ROWSTATE, or ROWVALIDFROM and ROWVALIDTO for
    DateInterval) are generated from the validity; never declare them as attributes.

    `attributes`, keys first: {name, datatype, flags, length, precision, format, enumeration,
    boolean_values, derived, public, properties}, as scaffold_attribute takes them.
    `datatype` may be written as in the text syntax: TEXT(100), TEXT(5)/UPPERCASE, NUMBER,
    ENUMERATION(CExampleStatus), LOOKUP(CExampleColor)/LIST. `flags` default A-IU-; KMI-L
    for a key, K---- for a server-set key, P... for a parent key. Keys are never public.
    A /LIST attribute gets DB_TABLE_COLUMN_DECLARE_TYPE VARCHAR2(4000) unless its properties
    set one.

    `associations` (references): {name, to_entity, keys, target_keys, use_columns,
    use_aliases, use_labels, delete_behaviour, delete_custom, parent, view_reference,
    properties}, as scaffold_reference takes them; keys must be attributes of this entity, or
    'Attr in OtherRef' for a value another of these references brings in.

    `states` (optional state machine): [{name, type, entry_actions, exit_actions,
    transitions}]. The state named {start} is the initial state; type FINAL marks an end
    state. A transition is {event, condition, do_action, to_state}; an action is a DO_ACTION
    name or {condition, do_action}. Example: [{"name": "{start}", "transitions":
    [{"to_state": "Planned"}]}, {"name": "Planned", "transitions": [{"event": "Release",
    "to_state": "Released"}]}, {"name": "Released"}].

    With write=True the file is written to <component>/model/<component>/ in the Cust
    workspace (CRLF, no BOM); an existing file is never overwritten. Then `generate` it and
    run scaffold_cdb for the table. The notes include the user's design preferences for
    entities, if any.
    """
    try:
        r = await asyncio.to_thread(scaffold.new_entity, name, component, attributes, associations, states, kind,
                                    properties, validity)
        if write and not r["exists"]:
            await asyncio.to_thread(scaffold.write, r["path"], r["text"])
            head = f"Wrote {r['path']}"
        else:
            head = f"File: {r['path']}" + (" (exists, not overwritten)" if r["exists"] else " (not written; write it there)")
    except ScaffoldError as e:
        return f"scaffold_entity: {e}"
    notes = "\n".join(f"- {n}" for n in r["notes"])
    return f"{head}\n{notes}\n\n{r['text']}"


@mcp.tool()
async def scaffold_entity_additions(
    name: str,
    attributes: list[dict] | None = None,
    associations: list[dict] | None = None,
    history: str | None = None,
    component: str | None = None,
    write: bool = False,
) -> str:
    """Add several attributes and references to an entity's -Cust.entity in one call: the whole
    file back with them in the generator's element order (into its ATTRIBUTES and ASSOCIATIONS,
    or new blocks in the right place) and a history line on top of its history comment (a new
    COMMENTS block if it has none). The file's line endings are kept.

    `name`: the entity (CustomerOrder, CExampleThing), without -Cust. For a Core entity with
    no -Cust.entity yet, the file starts as the minimal Cust file. A new Cust entity must
    exist already (scaffold_entity makes one). `component` only for a Cust entity, when its
    file isn't found by name.

    `attributes` and `associations` take the same objects as scaffold_entity's (datatype as
    in the text syntax, flags default A-IU-). List only what you add: names already in the
    file or in Core are refused. Reference keys may be the entity's Core or Cust attributes,
    or 'Attr in OtherRef' for a value another reference brings in. `history` is the history
    text (default "Added <names>."), signed with the `sign` setting (the placeholder SIGN
    when it isn't set).

    With write=True the file is written (created for a Core entity, or replaced with the
    added text). Then `generate` it and run scaffold_cdb for the new stored columns. The
    notes include the user's design preferences for entities, if any.
    """
    try:
        r = await asyncio.to_thread(scaffold.add_to_entity, name, attributes, associations, history, component)
        if write:
            if r["exists"]:
                await asyncio.to_thread(scaffold.extend, r["path"], r["text"])
            else:
                await asyncio.to_thread(scaffold.write, r["path"], r["text"])
            head = f"Wrote {r['path']}"
        else:
            head = f"File: {r['path']} (not written; replace it with this)" if r["exists"] else \
                f"File: {r['path']} (not written; write it there)"
    except ScaffoldError as e:
        return f"scaffold_entity_additions: {e}"
    notes = "\n".join(f"- {n}" for n in r["notes"])
    return f"{head}\n{notes}\n\n{r['text']}"


# ---------------------------------------------------------------------------------------
# Prompts: step-by-step walkthroughs of common Cust tasks
# ---------------------------------------------------------------------------------------


@mcp.prompt(name="add-cust-attribute", title="Add a Cust attribute to an entity")
def add_cust_attribute(entity: str, attribute: str, purpose: str, show_in_client: str = "") -> str:
    """Entity attribute through to the client: entity XML, .cdb, views, projection, client."""
    show = f"Show it in the client: {show_in_client}" if show_in_client.strip() else ""
    return prompts.render("add-cust-attribute", PREFERENCES, entity=entity, attribute=attribute, purpose=purpose, show=show)


@mcp.prompt(name="new-cust-entity", title="Create a new Cust entity")
def new_cust_entity(name: str, component: str, purpose: str) -> str:
    """New entity with its enumerations (or lookups, per the value_lists preference), table script and optional business logic."""
    return prompts.render("new-cust-entity", PREFERENCES, name=name, component=component.upper(), purpose=purpose)


@mcp.prompt(name="extend-enumeration", title="Add values to an enumeration")
def extend_enumeration(enumeration: str, values: str) -> str:
    """Add values to a Core or Cust enumeration and update the code that branches on them."""
    return prompts.render("extend-enumeration", PREFERENCES, enumeration=enumeration, values=values)


@mcp.prompt(name="override-plsql-method", title="Override a PL/SQL method")
def override_plsql_method(unit: str, method: str, goal: str) -> str:
    """@Override a Core method in a -Cust.plsql with the exact signature and super()."""
    return prompts.render("override-plsql-method", PREFERENCES, unit=unit, method=method, goal=goal)


@mcp.prompt(name="add-cust-view-columns", title="Add columns to a Core view")
def add_cust_view_columns(view: str, columns: str) -> str:
    """@Override VIEW in a -Cust.views file, listing only the new columns."""
    return prompts.render("add-cust-view-columns", PREFERENCES, view=view, columns=columns)


@mcp.prompt(name="override-projection-entity", title="Change an entity in a projection")
def override_projection_entity(projection: str, entity: str, change: str) -> str:
    """@Override entity in a -Cust.projection: attributes, references, actions."""
    return prompts.render("override-projection-entity", PREFERENCES, projection=projection, entity=entity, change=change)


@mcp.prompt(name="new-client-page", title="Build a new page")
def new_client_page(component: str, purpose: str) -> str:
    """Projection, .plsvc and client for a new page; with ui_structure = "fragments", a fragment included into an existing client and projection."""
    return prompts.render("new-client-page", PREFERENCES, component=component.upper(), purpose=purpose)


# ---------------------------------------------------------------------------------------
# Real examples
# ---------------------------------------------------------------------------------------


@mcp.tool()
async def find_examples(
    pattern: str,
    file_type: str | None = None,
    scope: str = "both",
    limit: int = 8,
    context: int = 3,
    case_sensitive: bool = False,
) -> str:
    """Find real uses of a construct in the Cust workspace first, then in Core.

    `pattern` is a regular expression matched line by line. `file_type` is one of entity,
    enumeration, utility, plsql, plsvc, views, storage, projection, client, fragment, ins,
    cdb, upg, ini, or a file-name glob such as '*-Cust.plsql'. `scope` is both, cust or core.

    Returns how many matches and files each scope has, by component, then up to `limit`
    excerpts (one per file, spread over components) with `context` lines around the first
    match. If Core uses a pattern, it's valid IFS; the counts show how common it is.

    Model files (.entity, .enumeration, .utility) are XML on disk, so search for the XML
    element, not the text syntax: for example '<USE_DEFINITION>' or
    '<DB_IMPLEMENTATION>lookup'. For PL/SQL search for annotations or method names, such as
    '@Override' with file_type '*-Cust.plsql', or 'PROCEDURE Check_Insert___'.
    """
    try:
        return await asyncio.to_thread(examples.find, pattern, file_type, scope, limit, context, case_sensitive)
    except ExamplesError as e:
        return f"find_examples: {e}"


# ---------------------------------------------------------------------------------------
# Docs and skills
# ---------------------------------------------------------------------------------------


@mcp.tool()
def search_docs(query: str, limit: int = 10) -> str:
    """Search the IFS developer documentation vault (Marble language, Base Server, patterns).

    Returns note titles, paths, tags and a snippet. Read a note with `read_doc`.
    """
    return docs.search(query, limit)


@mcp.tool()
def read_doc(note: str, heading: str | None = None) -> str:
    """Read a documentation note by title, alias, wikilink or vault path. Give `heading` to read one section."""
    return docs.read(note, heading)


@mcp.tool()
def list_skills() -> str:
    """List the agent skills: authoritative, Core-checked guidance for each IFS file type."""
    return docs.skills_summary()


@mcp.tool()
def read_skill(name: str, file: str | None = None) -> str:
    """Read a skill's SKILL.md, or one of its other files. Read the matching skill before writing that file type.

    SKILL.md ends with the user's design preferences for that skill, if any: they choose
    between the valid options the skill describes.
    """
    return docs.read_skill(name, file)


def _register_skill_resources() -> None:
    def make_reader(n: str):
        def reader() -> str:
            return docs.read_skill(n)

        return reader

    for name in docs.skill_dirs():
        mcp.resource(f"skill://{name}", name=name, mime_type="text/markdown")(make_reader(name))


_register_skill_resources()


USAGE = """\
usage:
  ifs-dev-mcp             run the MCP server on stdin/stdout (what an MCP client starts)
  ifs-dev-mcp --status    print the configuration and what's missing, then exit
  ifs-dev-mcp --version   print the version
"""


async def _print_status() -> None:
    try:
        print(await status())
    finally:
        await depmap.close()
        await codegen.close()


def main() -> None:
    args = sys.argv[1:]
    if args in (["--version"], ["-V"]):
        print(f"ifs-dev-mcp {__version__}")
    elif args == ["--status"]:
        asyncio.run(_print_status())
    elif args in (["--help"], ["-h"]):
        print(USAGE, end="")
    elif args:
        print(f"unknown arguments: {' '.join(args)}\n{USAGE}", end="", file=sys.stderr)
        sys.exit(2)
    else:
        run_stdio(mcp)


if __name__ == "__main__":
    main()
