
## Rules for every step

- Change only Cust files in the Cust workspace. Never edit Core, never edit `build/gen`, and never deploy: the developer deploys from Developer Studio.
- Before writing a file of a kind, read its skill (`read_skill`). The skills were checked against IFS Core and are the authority, ahead of general knowledge of IFS.
- Start new files from `scaffold_cust_file`. Build entity XML with `scaffold_entity_additions` (or `scaffold_attribute` and `scaffold_reference`), not by hand.
- Use `find_examples` to see how Core and the workspace write a construct before you write it. Copy the pattern, not proprietary code.
- After each file: `validate` it, then `generate` it (or `generate_diff` to see exactly what changed). Fix every ERROR before moving on. Read the generated code with `read_generated` when you need to confirm a result.
- Run `findings` on the files you changed; fix what it reports about your code (for example `CONNECTION_MISSING`, `DYNAMIC_NOT_GUARDED`).
- Name new things with the customization prefix the workspace uses (see `find_examples` and the Customization Naming note).

## When you finish

List every file you created or changed, what each change does, anything you couldn't verify, and what the developer has to do in Developer Studio (for example create the `.cdb`/`.ins` with the Database Change Script wizard, deploy, grant the projection).
