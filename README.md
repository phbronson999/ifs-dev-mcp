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
| 1 | Python 3.11+ (3.13 tested) | Runs the server | [python.org](https://www.python.org/downloads/) or `winget install Python.Python.3.13`. Use the `py` launcher if an older Python is first on your `PATH` |
| 2 | Java 11+ | Runs IFS's code generator (it doesn't run on Java 8) | For example [Microsoft Build of OpenJDK 11](https://learn.microsoft.com/java/openjdk/download). If Java 8 comes first on your `PATH`, set `java` in the config |
| 3 | IFS Cloud Development Kit (VS Code extension) | Downloads IFS's code generator, `ifs-dev-buildtasks.jar` | VS Code Marketplace: **IFS Cloud Development Kit** (`ifs.ifsclouddevelopmentkit`, 0.0.11 tested). The JAR is under the IFS Development License: use your own install, never commit or share it |
| 4 | A Developer Studio project | The Cust workspace the agent edits | Your project's `workspace` folder, next to its `build\gen` |
| 5 | The Core files checkout | The layer below Cust: what the agent reads, extends and generates against | The `core-files\<version>\checkout` folder Developer Studio uses for the project |
| 6 | The solution set | So generation sees only the Core components you have, as Developer Studio does | `customer-baseline\fndbas\solutionset.yaml` in the project's parent folder (found automatically) |
| 7 | `ifsdep-ai.exe` | The dependency map | `ifsdep-ai.exe` from the latest [ifs-dependency-map release](https://github.com/phbronson999/ifs-dependency-map/releases) (v0.5.1 tested) |
| 8 | The docs vault | Notes and skills | Internal: clone the IFS-Tech-Docs vault repo; it has every skill. Public: **Download as Obsidian vault** on the [docs site](https://phbronson999.github.io/ifs-dev-docs) (see [Known gaps](#known-gaps)) |
| 9 | An MCP client | Runs the agent | [Claude Code](https://claude.com/claude-code) (recommended) or VS Code with GitHub Copilot |

Plan for about 8 GB of free memory while the agent works: the generator runs with `-Xmx6g`, and scaffolding briefly starts a second generator.

## Setup

Do the steps in order. Everything the server keeps for itself goes in `%LOCALAPPDATA%\ifs-dev-mcp\` (see [Data folder](#data-folder)).

### 1. Install the server

```
git clone https://github.com/phbronson999/ifs-dev-mcp.git
cd ifs-dev-mcp
py -3.13 -m venv .venv
.venv\Scripts\pip install -e .
```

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

It takes about a minute and a half on a full Core. You only do this once: the server rebuilds the index in the background whenever Cust files change.

### 4. Get the docs vault

Clone the vault repo (internal) or unzip the vault download from the docs site. The server reads its notes and the skills in its `.claude\skills\` folder; Obsidian isn't needed.

### 5. Write the config

Copy [config.example.toml](config.example.toml) to `%LOCALAPPDATA%\ifs-dev-mcp\config.toml` and set at least `java`, `cust`, `core` and `docs`. Any setting can also be an environment variable, `IFS_DEV_MCP_<KEY>` (for example `IFS_DEV_MCP_GEN_MODE`).

The example starts in shadow mode (see [Start in shadow mode](#start-in-shadow-mode)).

### 6. Register the server

**Claude Code**, for every folder you work in:

```
claude mcp add --scope user ifs-dev -- C:\path\to\ifs-dev-mcp\.venv\Scripts\ifs-dev-mcp.exe
claude mcp get ifs-dev
```

Or for one project only, a `.mcp.json` in the folder you start Claude Code from:

```json
{
  "mcpServers": {
    "ifs-dev": { "command": "C:\\path\\to\\ifs-dev-mcp\\.venv\\Scripts\\ifs-dev-mcp.exe" }
  }
}
```

**VS Code (Copilot):** the same command in `.vscode/mcp.json` under `"servers"`, with `"type": "stdio"`.

### 7. Check it

Ask the agent to run the `status` tool. It lists every path, any configuration problem, the generator's version and target, how many Core components the solution set leaves out, and the state of the dependency index. Then run the tests (below); they use the same config.

## Start in shadow mode

Before letting the agent write into your project's `build\gen`, run with `gen_mode = "shadow"`:

1. Have the agent make a real change. It edits your workspace, but generates into a private copy.
2. Read what it wrote. After Developer Studio has generated the same files, `compare_with_devstudio` shows whether the output matches.
3. When you trust the results, switch to `gen_mode = "in-place"`, so the files the agent generates are the ones Developer Studio deploys.

## Tools

| Group | Tools |
|---|---|
| Code generator | `validate`, `generate`, `generate_diff`, `read_generated`, `compare_with_devstudio` |
| Dependency map | `unit`, `find`, `callers`, `callees`, `impact`, `trace`, `findings`. When Cust files change, the index is rebuilt in the background and swapped in; other queries note that they may be stale, and `findings` waits for the rebuild |
| Scaffolding | `scaffold_cust_file` (entity, enumeration, utility, plsql, plsvc, views, storage, projection, client: path, header, sections; `-Cust` extensions of Core units or new Cust units; plsql `@Override` stubs with the exact signature from Core or IFS's generated base; the `-Cust` model file the generator needs alongside Cust source; `write=True` writes new files with CRLF), `scaffold_attribute` and `scaffold_reference` (model XML in the generator's element order, from the text syntax's flags) |
| Real examples | `find_examples`: a construct's uses in the Cust workspace, then Core (skipping components the solution set leaves out), with counts per component and short excerpts |
| Docs and skills | `search_docs`, `read_doc`, `list_skills`, `read_skill` (skills are also resources: `skill://<name>`) |
| Setup check | `status` |

**Prompts** walk the agent through common Cust tasks step by step, naming the tools and skills to use: `add-cust-attribute`, `new-cust-entity`, `extend-enumeration`, `override-plsql-method`, `add-cust-view-columns`, `override-projection-entity`, `new-client-page`. In Claude Code they appear as slash commands, for example `/mcp__ifs-dev__add-cust-attribute`. They're Markdown templates in [src/ifs_dev_mcp/prompts/](src/ifs_dev_mcp/prompts/).

The loop the server teaches the agent: look up (`unit`, `find_examples`, docs, skills) → write the Cust file (start from `scaffold_cust_file`) → `validate` → `generate` or `generate_diff` and read the output → `findings` on the changed files.

## Generation modes

- **`in-place`** (the default when the config doesn't set it): generates into the project's real `build\gen`, exactly like Developer Studio, so Developer Studio deploys what the agent generated. Developer Studio marks some generated files read-only; the generator overwrites them and keeps the flag, and new files are left writable. Any output that lands outside `build\gen` is reported as an error.
- **`shadow`**: the workspace is mirrored into `%LOCALAPPDATA%\ifs-dev-mcp\shadow\workspace` (only changed files are copied) and generated there; Developer Studio's `build\gen` is never touched. `compare_with_devstudio` diffs the two outputs.

## Known gaps

What we found while building and testing it. Most are handled by the server or the skills; they're listed so you know where to look when something goes wrong.

- **The generator doesn't check PL/SQL bodies.** It merges broken `.plsql` into the package without an error. `generate` therefore syntax-checks `.plsql`, `.plsvc`, `.views` and `.storage` files first and stops on errors. Neither checks names or types inside a body: a misspelled column or API only fails when Oracle compiles the deployed package.
- **`generate` stops at the first bad `@Override`.** Fix it and generate again until it's clean.
- **Every Cust source file needs its `-Cust` model file.** A `-Cust.plsql` without a `-Cust.entity` (or `.utility`) in the workspace gives "No valid file to generate code for". `scaffold_cust_file` provides the model file when it's missing.
- **The generator writes next to the real folder of the file it generates**, even through a link. Never point it at a Core file: it would write a `build\gen` next to the Core checkout. The server only generates workspace files, and makes its own copies for reference generation.
- **Cust components don't deploy `.cre` files.** New tables and columns need a `.cdb` script. The agent writes it from the generated `.cre`, but Developer Studio's Database Change Script wizard normally creates it together with its `.ins`.
- **Projection references are never exposed automatically.** Entity attributes are; every reference, new or already on the Core entity, needs an `@Override entity` in the projection. The prompts say so; the `marble-projection` skill doesn't yet ([vault issue #153](https://github.com/phbronson999/Obsidian-IFS-Tech-Docs-Vault/issues/153)).
- **Dynamic dependencies must match `deploy.ini`.** `findings` checks it (`CONNECTION_MISSING`, `DYNAMIC_NOT_GUARDED`). Its fix text suggests annotating public methods, where the annotation isn't allowed; use `$IF ... $ELSE ... $END` instead ([ifs-dependency-map #27](https://github.com/phbronson999/ifs-dependency-map/issues/27)).
- **Index rebuilds are full rebuilds** (about 1.5 minutes), so `findings` right after an edit waits that long ([ifs-dependency-map #28](https://github.com/phbronson999/ifs-dependency-map/issues/28)).
- **The public vault download doesn't have the Base Server skills yet** (`marble-entity`, `marble-enumeration`, `marble-utility`, `marble-plsql`, `marble-views-storage`). Use the vault repo until the next site update.
- **The generator is driven through a private extension request.** `generateCodeWithSecondaryLocation` isn't documented and may change between extension versions. It's isolated in [codegen.py](src/ifs_dev_mcp/codegen.py); check `status` after updating the extension.
- **Windows only, so far.** The Core view uses directory junctions; there's a symlink fallback for other systems, but it hasn't been tested.

## How it works

### The code generator

The JAR runs as a language server (`java -jar ifs-dev-buildtasks.jar -lsp`), the same way the VS Code extension runs it, kept alive for the session because the JVM is slow to start. Diagnostics come from `textDocument/publishDiagnostics` and cover syntax only. Generation uses the extension's `generateCodeWithSecondaryLocation [fileUri, corePath]` request. Semantic problems, such as a reference to a model that doesn't exist, show up as `ERROR` lines in the generator log.

### Solution set

The generator treats a component as installed when its folder exists in the Core location, and keeps `@DynamicComponentDependency` code for every component it finds. Developer Studio only shows it the components in the customer's solution set, so this server does the same: it builds a Core view in `%LOCALAPPDATA%\ifs-dev-mcp\core-view\` out of directory junctions to the enabled components (nothing is copied) and generates against that. Without it, for example, `InventoryPart` gets `mromfg` code that Developer Studio leaves out.

### Reference generation

Override stubs for methods that only exist in generated code (for example `Check_Insert___` on an entity whose Core `.plsql` doesn't override it) need IFS's generated `-Base.plsql`. The unit's Core files are copied into `%LOCALAPPDATA%\ifs-dev-mcp\reference\workspace` and generated there; the server refuses the result if any output lands outside that folder.

## Data folder

`%LOCALAPPDATA%\ifs-dev-mcp\`:

| Path | What |
|---|---|
| `config.toml` | Your settings |
| `codegen\<version>\` | The generator JAR, when it doesn't come from the VS Code extension (optional) |
| `bin\ifsdep-ai.exe`, `depmap\ifsdep-ai.idx` | The dependency map and its index (`depmap\rebuild\` while rebuilding) |
| `core-view\` | Junctions to the Core components the solution set enables |
| `shadow\` | Shadow mode's workspace copy and its `build\gen` |
| `reference\` | Core units copied and generated for override signatures |
| `outputs-<mode>.json` | Which files each source produced, for `generate_diff` |

Everything except `config.toml`, the JAR and `ifsdep-ai.exe` can be deleted; it's rebuilt as needed.

## Tests

```
.venv\Scripts\pip install -e ".[test]"
.venv\Scripts\pytest
```

Tests that need Java, the JAR, the index or a workspace are skipped when those aren't configured. The live tests use scratch workspaces and never touch your project. A full run, including generating real Core units and an end-to-end attribute change from entity to client, takes about two and a half minutes.
