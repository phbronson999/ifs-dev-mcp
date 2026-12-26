# ifs-dev-mcp

An MCP server that helps an AI agent (Claude Code, GitHub Copilot, or any MCP client) write IFS Cloud customization code in the Cust layer: `.entity`, `.enumeration`, `.utility`, `.plsql`, `.plsvc`, `.views`, `.storage`, `.projection`, `.client`, `.fragment` and the rest.

General-purpose agents are weak at IFS work, Base Server files especially: the model files are XML on disk, the generator is strict about element order, and the rules that matter (layers, `@Override` signatures, dynamic dependencies, `.cdb` scripts) aren't written down in one place. This server gives the agent:

| Backend | What the agent gets |
|---|---|
| IFS's code generator (`ifs-dev-buildtasks.jar`) | IFS's own syntax checks, and the same generated output Developer Studio produces (`.api`, `.apy`, `.apv`, `.cre`, projection and client metadata) |
| [ifs-dependency-map](https://github.com/phbronson999/ifs-dependency-map) (`ifsdep-ai`) | How Core and Cust code connect: definitions, overrides, callers, impact, method traces, and rule findings such as missing `deploy.ini` connections |
| The IFS developer docs vault | Notes and agent skills, one skill per file type. The skills were checked against IFS Core and are the guidance the agent follows |

The agent never deploys. The developer reviews the changes and deploys from Developer Studio.

> [!NOTE]
> Not affiliated with IFS. Built and tested on Windows against IFS Cloud 25R1 (25.1.16) with the 25R1-GA code generator (build 25.1.0.0576). Other releases may differ.

## What you need

| | What | Why | Where to get it |
|---|---|---|---|
| 1 | `ifs-dev-mcp.exe` | The server. It has its own Python: nothing else to install for it | `ifs-dev-mcp.exe` and `config.example.toml` from the latest [ifs-dev-mcp release](https://github.com/phbronson999/ifs-dev-mcp/releases) |
| 2 | Java 11+ | Runs IFS's code generator (it doesn't run on Java 8) | For example [Microsoft Build of OpenJDK 11](https://learn.microsoft.com/java/openjdk/download). If Java 8 comes first on your `PATH`, set `java` in the config |
| 3 | IFS Cloud Development Kit (VS Code extension) | Downloads IFS's code generator, `ifs-dev-buildtasks.jar` | VS Code Marketplace: **IFS Cloud Development Kit** (`ifs.ifsclouddevelopmentkit`, 0.0.11 tested; `status` warns when the installed extension or generator differs). The JAR is under the IFS Development License: use your own install, never commit or share it |
| 4 | A Developer Studio project | The Cust workspace the agent edits | Your project's `workspace` folder, next to its `build\gen` |
| 5 | The Core files checkout | The layer below Cust: what the agent reads, extends and generates against | The `core-files\<version>\checkout` folder Developer Studio uses for the project |
| 6 | The solution set | So generation sees only the Core components you have, as Developer Studio does | `customer-baseline\fndbas\solutionset.yaml` in the project's parent folder (found automatically) |
| 7 | `ifsdep-ai.exe` | The dependency map | `ifsdep-ai.exe` from the latest [ifs-dependency-map release](https://github.com/phbronson999/ifs-dependency-map/releases) (v0.5.4 or later; v0.5.6 tested) |
| 8 | The docs vault | Notes and skills | Internal: clone the IFS-Tech-Docs vault repo; it has every skill. Public: **Download as Obsidian vault** on the [docs site](https://phbronson999.github.io/ifs-dev-docs) |
| 9 | An MCP client | Runs the agent | [Claude Code](https://claude.com/claude-code) (recommended) or VS Code with GitHub Copilot |

Plan for about 8 GB of free memory while the agent works: the generator runs with `-Xmx6g`, and scaffolding briefly starts a second generator.

## Setup

Do the steps in order. Everything the server keeps for itself goes in `%LOCALAPPDATA%\ifs-dev-mcp\` (see [Data folder](#data-folder)).

### 1. Install the server

Download `ifs-dev-mcp.exe` and `config.example.toml` from the latest [release](https://github.com/phbronson999/ifs-dev-mcp/releases) and put the exe in `%LOCALAPPDATA%\ifs-dev-mcp\bin\`:

```
mkdir %LOCALAPPDATA%\ifs-dev-mcp\bin
move ifs-dev-mcp.exe %LOCALAPPDATA%\ifs-dev-mcp\bin\
```

The exe isn't signed, so SmartScreen may warn the first time it runs. It takes a few seconds to start (about 7 on a typical machine; longer the first time, while antivirus scans it). An MCP client starts it once per session.

To run it from a clone with your own Python instead, see [Run from source](#run-from-source).

### 2. Get the code generator

1. Install Java 11+ and note the path to its `java.exe`.
2. In VS Code, install **IFS Cloud Development Kit**, then run **IFS: Select Code Generator Target Version** from the command palette and pick the version that matches your environment (for example `25R1-GA`). The extension downloads the JAR to `%APPDATA%\Code\User\globalStorage\ifs.ifsclouddevelopmentkit\<version>\`.
3. The server finds the JAR there by itself (the highest version folder). To use a specific one, set `jar` in the config. Without VS Code, copy the JAR to `%LOCALAPPDATA%\ifs-dev-mcp\codegen\<version>\ifs-dev-buildtasks.jar` instead.

### 3. Build the dependency index

Put `ifsdep-ai.exe` in `%LOCALAPPDATA%\ifs-dev-mcp\bin\`, then build the index into `%LOCALAPPDATA%\ifs-dev-mcp\depmap\`:

```
mkdir %LOCALAPPDATA%\ifs-dev-mcp\depmap
%LOCALAPPDATA%\ifs-dev-mcp\bin\ifsdep-ai.exe init --core <Core checkout> --cust <project workspace> --workspace %LOCALAPPDATA%\ifs-dev-mcp\depmap
```

It takes about 22 seconds on a full 25R1 Core plus Cust, and also saves Core's files already read (`ifsdep-ai.core`, about 80 MB). You only do this once, and again after a Core update: whenever Cust files change, the server rebuilds the index in the background with `ifsdep-ai update`, which takes Core from that file (about 11 seconds).

### 4. Get the docs vault

Clone the vault repo (internal), or use **Download as Obsidian vault** on the [docs site](https://phbronson999.github.io/ifs-dev-docs) and unzip the download. The server reads its notes and the skills in its `.claude\skills\` folder; Obsidian isn't needed.

### 5. Write the config

Copy `config.example.toml` (from the release, or [here](config.example.toml)) to `%LOCALAPPDATA%\ifs-dev-mcp\config.toml` and set at least `java`, `cust`, `core` and `docs`. Any setting can also be an environment variable, `IFS_DEV_MCP_<KEY>` (for example `IFS_DEV_MCP_GEN_MODE`).

Set `sign` to your signature, and the history lines of scaffolded files and `.cdb` scripts are signed with it. Without it they get the placeholder `SIGN`, and the scaffolding tools remind you to replace it.

The example starts in shadow mode (see [Start in shadow mode](#start-in-shadow-mode)).

Optionally, add your design preferences (see [Design preferences](#design-preferences)).

### 6. Register the server

**Claude Code**, for every folder you work in:

```
claude mcp add --scope user ifs-dev -- %LOCALAPPDATA%\ifs-dev-mcp\bin\ifs-dev-mcp.exe
claude mcp get ifs-dev
```

Or for one project only, a `.mcp.json` in the folder you start Claude Code from:

```json
{
  "mcpServers": {
    "ifs-dev": { "command": "C:\\Users\\<you>\\AppData\\Local\\ifs-dev-mcp\\bin\\ifs-dev-mcp.exe" }
  }
}
```

**VS Code (Copilot):** the same command in `.vscode/mcp.json` under `"servers"`, with `"type": "stdio"`.

### 7. Check it

Run `%LOCALAPPDATA%\ifs-dev-mcp\bin\ifs-dev-mcp.exe --status`, or ask the agent to run the `status` tool. It lists every path, any configuration problem (a missing Java included), whether `sign` is set, the generator's version and target, how many Core components the solution set leaves out, and the state of the dependency index.

## Start in shadow mode

Before letting the agent write into your project's `build\gen`, run with `gen_mode = "shadow"`:

1. Have the agent make a real change. It edits your workspace, but generates into a private copy.
2. Read what it wrote. After Developer Studio has generated the same files, `compare_with_devstudio` shows whether the output matches.
3. When you trust the results, switch to `gen_mode = "in-place"`, so the files the agent generates are the ones Developer Studio deploys.

## Tools

| Group | Tools |
|---|---|
| Code generator | `validate` (IFS's syntax check, plus an error for a key attribute marked public in an `.entity`: it generates cleanly but the `.api` fails to compile on deploy), `generate`, `generate_diff`, `read_generated`, `compare_with_devstudio` (when a `.plsql`/`.plsvc` fails to generate, every `@Override`/`@Overtake` with no base is listed, not just the first the generator stops at) |
| Dependency map | `unit`, `find`, `callers`, `callees`, `impact`, `trace`, `findings`. When Cust files change, the index is rebuilt in the background and swapped in; other queries note that they may be stale, and `findings` waits for the rebuild. `findings` lists findings that involve Cust code; `include_core` adds Core-only ones |
| Scaffolding | `scaffold_cust_file`, `scaffold_entity`, `scaffold_entity_additions`, `scaffold_attribute`, `scaffold_reference`, `scaffold_cdb`: see [Scaffolding](#scaffolding) |
| Real examples | `find_examples`: a construct's uses in the Cust workspace, then Core (skipping components the solution set leaves out), with counts per component and short excerpts |
| Docs and skills | `search_docs`, `read_doc`, `list_skills`, `read_skill` (skills are also resources: `skill://<name>`; a skill ends with your [design preferences](#design-preferences) for it) |
| Setup check | `status` |

**Prompts** walk the agent through common Cust tasks step by step, naming the tools and skills to use: `add-cust-attribute`, `new-cust-entity`, `extend-enumeration`, `override-plsql-method`, `add-cust-view-columns`, `override-projection-entity`, `new-client-page`. In Claude Code they appear as slash commands, for example `/mcp__ifs-dev__add-cust-attribute`. They're Markdown templates in [src/ifs_dev_mcp/prompts/](src/ifs_dev_mcp/prompts/), and they follow your [design preferences](#design-preferences).

The loop the server teaches the agent: look up (`unit`, `find_examples`, docs, skills) → write the Cust file (start from `scaffold_cust_file`) → `validate` → `generate` or `generate_diff` and read the output → `findings` on the changed files.

## Scaffolding

The scaffolding tools write the skeletons the agent starts from. Each entry is one tool.

- **`scaffold_cust_file`**: a new file of one kind (entity, enumeration, lookup, utility, plsql, plsvc, views, storage, projection, client, fragment) with its path, header and sections.
  - A plsvc belongs to the projection or fragment of its name.
  - A lookup is a new lookup entity skeleton (text key, `ClientValue`, `SeqNo`, validity `ActiveHiddenBlocked`) with a note on seeding its values in a `.ins`. The validity columns (`ROWSTATE`, or `ROWVALIDFROM`/`ROWVALIDTO` for `DateInterval`) are generated from the validity and are never declared as attributes; this applies to `scaffold_entity` lookups too.
  - It makes `-Cust` extensions of Core units or new Cust units; the component comes from their `-Cust` model file once it is in the workspace.
  - plsql `@Override` stubs have the exact signature from Core or IFS's generated base. For a new Cust entity that is its own generated base, plus bodies for the methods that base declares without one, such as state-machine actions. For an entity, it stubs the check and delete methods its `CUSTOM`/`CUSTOMLIST` references name, with the parameters Reference_SYS passes.
  - It also gives the `-Cust` model file the generator needs alongside Cust source.
  - `write=True` writes new files with CRLF.
- **`scaffold_entity`**: a whole new Cust entity or lookup in one call, as the complete `-Cust.entity`: attributes, references, validity, code generation properties and an optional state machine. A lookup has the same properties, validity and `.ins` note as `scaffold_cust_file kind=lookup`. Types can be written as in the text syntax, such as `TEXT(5)/UPPERCASE` or `LOOKUP(X)/LIST`. It never overwrites a file.
- **`scaffold_entity_additions`**: several attributes and references added to an entity's `-Cust.entity` in one call, in the generator's element order, with a history line on top and the file's line endings kept. For a Core entity without one, it writes the minimal Cust file first.
- **`scaffold_attribute`** and **`scaffold_reference`**: model XML in the generator's element order, from the text syntax's flags.
  - Keys are never public, and a `/LIST` attribute gets a column wide enough for several values.
  - References can key on a value another reference brings in (`Attr in OtherRef`), label brought-in values, be a `viewreference`, and use custom delete behavior with its check and delete methods, with a note that the `-Cust.plsql` must implement them.
  - A method name ending in `___` is refused, as they must be public package methods.
- **`scaffold_cdb`**: the `.cdb` database change script from the generated `.cre` files: a new Cust table, or only what the Cust layer adds to a Core table, minus what existing `.cdb` files already create.
  - One `.cdb` per feature is the norm: a feature's entities go in one file named for the feature, each table followed by its indexes and sequences, parents first.
  - Later additions extend that file: new columns in the table's own block, new tables at the end, a new history line on top.
  - With `cdb = "per_entity"`, a new `.cdb` per entity change instead.

## Generation modes

- **`in-place`** (the default when the config doesn't set it): generates into the project's real `build\gen`, exactly like Developer Studio, so Developer Studio deploys what the agent generated. Developer Studio marks some generated files read-only; the generator overwrites them and keeps the flag, and new files are left writable. Any output that lands outside `build\gen` is reported as an error.
- **`shadow`**: the workspace is mirrored into `%LOCALAPPDATA%\ifs-dev-mcp\shadow\workspace` (only changed files are copied) and generated there; Developer Studio's `build\gen` is never touched. `compare_with_devstudio` diffs the two outputs.

## Design preferences

The skills describe what IFS supports. Where IFS allows several valid designs, a `[preferences]` section at the end of `config.toml` says which one you want:

```toml
[preferences]
ui_structure = "fragments"
value_lists = "lookups"
cdb = "per_feature"
history = "Date history lines MMDDYY, and put the newest entry first."
```

A value is a named option or a short rule in your own words. Each preference goes with some skills: `read_skill` adds it to the end of their `SKILL.md`, the server instructions list it, and `scaffold_cust_file` and `scaffold_cdb` repeat it in their notes for those file types. `status` lists the preferences it read, and any it couldn't.

The prompts list the preferences for the skills they use, and some named options change their steps:

| Option | Prompt | Steps |
|---|---|---|
| `ui_structure = "fragments"` | `new-client-page` | A Cust fragment with the page, included into an existing client and its projection, instead of a new projection and client |
| `value_lists = "lookups"` | `new-cust-entity`, `add-cust-attribute` | A lookup entity for a new list of values, instead of an enumeration |
| `cdb = "per_entity"` | `new-cust-entity`, `add-cust-attribute` | A `.cdb` named for the entity change, instead of the feature's `.cdb` |

| Name | Options | Skills |
|---|---|---|
| `ui_structure` | `fragments`: several fragments included into fewer projections and clients. `projections`: one projection and one client per feature area | `marble-client`, `marble-projection`, `marble-fragment` |
| `value_lists` | `lookups`: a lookup entity over an enumeration, even for values that won't change; `scaffold_cust_file kind=enumeration` then writes a lookup entity for a new value list, and an enumeration only with `force_enumeration=True`. `enumerations`: an enumeration for a fixed list | `marble-entity`, `marble-enumeration` |
| `cdb` | `per_feature`: one `.cdb` for all of a feature's database changes. `per_entity`: one per entity change; `scaffold_cdb` then writes a new `.cdb` named for `description` (default the entity), one entity per call, and doesn't extend the feature's `.cdb` | `marble-views-storage` |
| any other name | none: the text is the rule | every IFS skill (`marble-*`) |

Other skills in the vault, such as `obsidian-markdown`, get no preference unless a table names them. To choose the skills for a rule, use a table: `naming = { rule = "...", skills = ["marble-client", "marble-fragment"] }`.

## How it works

### The code generator

The JAR runs as a language server (`java -jar ifs-dev-buildtasks.jar -lsp`), the same way the VS Code extension runs it, kept alive for the session because the JVM is slow to start. Diagnostics come from `textDocument/publishDiagnostics` and cover syntax only. Generation uses the extension's `generateCodeWithSecondaryLocation [fileUri, corePath]` request. Semantic problems, such as a reference to a model that doesn't exist, show up as `ERROR` lines in the generator log.

### Where output goes

The generator writes `build\gen` next to the real folder of the file it generates, even through a junction or link, so generating a Core file would write beside the Core checkout. The server only generates workspace files, and refuses any result with output outside its expected folder.

### Solution set

The generator treats a component as installed when its folder exists in the Core location, and keeps `@DynamicComponentDependency` code for every component it finds. Developer Studio only shows it the components in the customer's solution set, so this server does the same: it builds a Core view in `%LOCALAPPDATA%\ifs-dev-mcp\core-view\` out of directory junctions to the enabled components (nothing is copied) and generates against that. Without it, for example, `InventoryPart` gets `mromfg` code that Developer Studio leaves out.

### Reference generation

Override stubs for methods that only exist in generated code (for example `Check_Insert___` on an entity whose Core `.plsql` doesn't override it) need IFS's generated `-Base.plsql`. The unit's Core files are copied into `%LOCALAPPDATA%\ifs-dev-mcp\reference\workspace` and generated there; the server refuses the result if any output lands outside that folder. A new Cust entity has no Core files: its stubs come from its own `-Base.plsql` in `build/gen`, so generate its `-Cust.entity` first.

## Data folder

`%LOCALAPPDATA%\ifs-dev-mcp\`:

| Path | What |
|---|---|
| `config.toml` | Your settings |
| `codegen\<version>\` | The generator JAR, when it doesn't come from the VS Code extension (optional) |
| `bin\ifs-dev-mcp.exe` | The server |
| `bin\ifsdep-ai.exe`, `depmap\ifsdep-ai.idx`, `depmap\ifsdep-ai.core` | The dependency map, its index, and Core's files already read |
| `core-view\` | Junctions to the Core components the solution set enables |
| `shadow\` | Shadow mode's workspace copy and its `build\gen` |
| `reference\` | Core units copied and generated for override signatures |
| `outputs-<mode>.json` | Which files each source produced, for `generate_diff` |

Everything except `config.toml`, the JAR and the two exes can be deleted; it's rebuilt as needed.

## Run from source

For working on the server. Needs Python 3.11+ (3.13 tested); use the `py` launcher if an older Python is first on your `PATH`.

```
git clone https://github.com/phbronson999/ifs-dev-mcp.git
cd ifs-dev-mcp
py -3.13 -m venv .venv
.venv\Scripts\pip install -e ".[test]"
```

Register `.venv\Scripts\ifs-dev-mcp.exe` with the MCP client instead of the released exe. It reads the same config.

### Build the exe

```
.venv\Scripts\pip install -e ".[build]"
.venv\Scripts\pyinstaller packaging\ifs-dev-mcp.spec --noconfirm
node packaging\smoke.mjs dist\ifs-dev-mcp.exe
```

`dist\ifs-dev-mcp.exe` is one file with its own Python and the prompt templates. Nothing from IFS goes in it: the code generator JAR stays your own install. `smoke.mjs` (Node) starts it as an MCP client would and checks the tools, a prompt and `status`. For each release tag, a GitHub workflow builds it and runs the same check on Windows Server Core, which has no Python.

## Tests

```
.venv\Scripts\pytest
```

To test a git worktree, set `PYTHONPATH=<worktree>\src` first. The `.venv` install points at the main checkout, and `tests/conftest.py` stops the run with a message if the imported `ifs_dev_mcp` isn't the one in the repo being tested.

Tests that need Java, the JAR, the index or a workspace are skipped when those aren't configured. The live tests use scratch workspaces and never touch your project. A full run, including generating real Core units and an end-to-end attribute change from entity to client, takes about five minutes.

The tests that run the code generator or the dependency index are marked `live`. To leave them out (about 15 seconds):

```
.venv\Scripts\pytest -m "not live"
```

A run that ends with fewer results than selected tests fails, and its last line starts with `INCOMPLETE RUN`. Pytest still prints the usual `N passed` summary after an interruption, so check the last line or the exit code, not only the count.
