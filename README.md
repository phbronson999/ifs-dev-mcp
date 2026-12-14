# ifs-dev-mcp

An MCP server that helps an AI agent write IFS Cloud customization (Cust layer) code: `.entity`, `.enumeration`, `.utility`, `.plsql`, `.views`, `.storage`, `.projection`, `.plsvc`, `.client`, `.fragment` and the other model files.

It gives the agent three things:

| Backend | What the agent gets |
|---|---|
| IFS's code generator (`ifs-dev-buildtasks.jar`) | IFS's own syntax diagnostics, and the same generated output Developer Studio produces (`.api`, `.apy`, `.views`, `.storage`, projection and client metadata) |
| [ifs-dependency-map](https://github.com/phbronson999/ifs-dependency-map) (`ifsdep-ai`) | How Core and Cust code connect: definitions, overrides, callers, impact, traces of PL/SQL methods, known problems |
| The [IFS developer docs](https://phbronson999.github.io/ifs-dev-docs) vault | Notes and agent skills. The skills are the authoritative guidance for each file type |

The agent never deploys. The developer deploys from Developer Studio.

> [!NOTE]
> Not affiliated with IFS. Checked against IFS Cloud 25R1 (25.1.16) with the 25R1-GA code generator (25.1.0.0576).

## Tools

| Group | Tools |
|---|---|
| Code generator | `validate`, `generate`, `generate_diff`, `read_generated`, `compare_with_devstudio` |
| Dependency map | `unit`, `find`, `callers`, `callees`, `impact`, `trace`, `findings`. When Cust files change, the index is rebuilt in the background and swapped in; other queries note that they may be stale, and `findings` waits for the rebuild |
| Scaffolding | `scaffold_cust_file` (entity, enumeration, utility, plsql, plsvc, views, storage, projection, client: path, header, sections; `-Cust` extensions of Core units or new Cust units; plsql `@Override` stubs with the exact signature from Core or IFS's generated base; the `-Cust` model file the generator needs alongside Cust source; `write=True` writes new files with CRLF), `scaffold_attribute` and `scaffold_reference` (model XML in the generator's element order, from the text syntax's flags) |
| Real examples | `find_examples`: a construct's uses in the Cust workspace, then Core (skipping components the solution set leaves out), with counts per component and short excerpts |
| Docs and skills | `search_docs`, `read_doc`, `list_skills`, `read_skill` (skills are also resources: `skill://<name>`) |
| Setup check | `status` |

**Prompts** walk an agent through common Cust tasks step by step, naming the tools and skills to use: `add-cust-attribute`, `new-cust-entity`, `extend-enumeration`, `override-plsql-method`, `add-cust-view-columns`, `override-projection-entity`, `new-client-page`. They live as Markdown templates in `src/ifs_dev_mcp/prompts/`.

The authoring loop the server's instructions teach: look up (`unit`, `find_examples`, docs, skills) → write the Cust file (start from `scaffold_cust_file`) → `validate` → `generate` or `generate_diff` and read the output. `generate` syntax-checks `.plsql`, `.plsvc`, `.views` and `.storage` files first and stops on errors, because the generator merges PL/SQL without checking it.

## Requirements

- Python 3.11+.
- Java 11+. The code generator doesn't run on Java 8.
- `ifs-dev-buildtasks.jar`. Install the **IFS Cloud Development Kit** VS Code extension and run **IFS: Select Code Generator Target Version**, or put the JAR in `%LOCALAPPDATA%\ifs-dev-mcp\codegen\<version>\`. It's under the IFS Development License and isn't included here.
- `ifsdep-ai.exe` from an [ifs-dependency-map release](https://github.com/phbronson999/ifs-dependency-map/releases), and an index built with `ifsdep-ai init --core <core checkout> --cust <workspace>`.
- A Developer Studio project (its `workspace` folder) and the matching Core files checkout.
- The docs vault, or the unzipped **Download as Obsidian vault** zip from the docs site.

## Setup

```
py -3.13 -m venv .venv
.venv\Scripts\pip install -e .
```

Copy [config.example.toml](config.example.toml) to `%LOCALAPPDATA%\ifs-dev-mcp\config.toml` and fill in the paths. Any setting can also be an environment variable, `IFS_DEV_MCP_<KEY>`.

### Claude Code

Add to `.mcp.json` in the folder you start Claude Code from (for example the Developer Studio workspace):

```json
{
  "mcpServers": {
    "ifs-dev": {
      "command": "C:\\path\\to\\ifs-dev-mcp\\.venv\\Scripts\\ifs-dev-mcp.exe"
    }
  }
}
```

### VS Code (Copilot)

Add the same command to `.vscode/mcp.json` under `"servers"`, with `"type": "stdio"`.

## Generation modes

- **`in-place`** (default): generates into the project's real `build\gen`, exactly like Developer Studio, so Developer Studio deploys what the agent generated. Developer Studio marks some generated files read-only; the generator overwrites them and keeps the flag, and new files are left writable. Any output that lands outside `build\gen` is reported as an error.
- **`shadow`**: the workspace is mirrored into `%LOCALAPPDATA%\ifs-dev-mcp\shadow\workspace` (only changed files are copied) and generated there; Developer Studio's `build\gen` is never touched. `compare_with_devstudio` diffs the two outputs. Use it to check the tool against Developer Studio, or to try changes without touching `build\gen`.

## Solution set

The code generator treats a component as installed when its folder exists in the Core location, and keeps `@DynamicComponentDependency` code for every component it finds. Developer Studio only shows it the components in the customer's solution set (`customer-baseline\fndbas\solutionset.yaml`), so this server does the same: it builds a Core view in `%LOCALAPPDATA%\ifs-dev-mcp\core-view\` out of directory junctions to the enabled components (nothing is copied) and generates against that. Without it, for example, `InventoryPart` gets `mromfg` code that Developer Studio leaves out.

## How the code generator is driven

The JAR runs as a language server (`java -jar ifs-dev-buildtasks.jar -lsp`), the same way the VS Code extension runs it. Diagnostics come from `textDocument/publishDiagnostics` and cover syntax only. Generation uses the extension's private `generateCodeWithSecondaryLocation [fileUri, corePath]` request, so it may change between extension versions; it is isolated in [codegen.py](src/ifs_dev_mcp/codegen.py). Semantic problems, such as a reference to a model that doesn't exist, show up as `ERROR` lines in the generator log.

## Tests

```
.venv\Scripts\pip install -e ".[test]"
.venv\Scripts\pytest
```

Tests that need Java, the JAR, the index or a workspace are skipped when those aren't configured.

## Reference generation

Override stubs for methods that only exist in generated code (for example `Check_Insert___` on an entity whose Core `.plsql` doesn't override it) need IFS's generated `-Base.plsql`. The generator writes its output into `build/gen` next to the real folder of the file it generates, so generating a Core file directly would write next to the Core checkout. Instead, the unit's Core files are copied into `%LOCALAPPDATA%\ifs-dev-mcp\reference\workspace` and generated there; the server refuses the result if any output lands outside that folder.
