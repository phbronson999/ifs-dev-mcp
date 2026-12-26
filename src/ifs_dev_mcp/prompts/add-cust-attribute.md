Add a Cust attribute **$attribute** to the entity **$entity**: $purpose
$show

Work through these steps in order.

1. **Look up.** Run `unit $entity` to see the Core entity, its component, its existing Cust files and the projections and clients that use it. Read the `marble-entity` skill.
<!-- if value_lists=lookups -->
2. **Entity.** If there's no `$entity-Cust.entity` in the workspace, start one with `scaffold_cust_file kind=entity name=$entity`. Add the attribute with `scaffold_attribute` inside `<ATTRIBUTES>`: pick the data type and the flags (usually `A-IU-` or `A-IUL` for an optional editable field). List only what you add; don't redeclare Core attributes. The user's `value_lists` preference: if the attribute holds a value from a list, type it `LOOKUP(<Lookup>)` with a lookup entity rather than `ENUMERATION(...)` (the `marble-entity` skill's Lookup Entity section; a new lookup comes from `scaffold_entity kind=lookup`). If the value comes from another entity, add a derived attribute and a `scaffold_reference` with `use_columns` instead.
<!-- else -->
2. **Entity.** If there's no `$entity-Cust.entity` in the workspace, start one with `scaffold_cust_file kind=entity name=$entity`. Add the attribute with `scaffold_attribute` inside `<ATTRIBUTES>`: pick the data type and the flags (usually `A-IU-` or `A-IUL` for an optional editable field). List only what you add; don't redeclare Core attributes. If the value comes from another entity, add a derived attribute and a `scaffold_reference` with `use_columns` instead.
<!-- end -->
3. **Check the entity.** `validate`, then `generate_diff` on `$entity-Cust.entity`. Expect the new column in the `.cre`, the view in the `.apv`, and a `Get_<Attribute>` function in the `.api`/`.apy` (unless the attribute is private).
<!-- if cdb=per_entity -->
4. **Database change.** Cust components don't deploy `.cre` files, so the new column needs a `.cdb` script. After generating the `-Cust.entity` (and `-Cust.storage` for an index), call `scaffold_cdb` for the entity: it builds the script from the generated `.cre` with only the columns and indexes the Cust layer adds, leaving out what existing `.cdb` files already create. Give a `description` that names this change, not the feature: the user's `cdb` preference is one `.cdb` per entity change. Review the result, and write it (`write=True`). The `marble-views-storage` skill explains the format.
<!-- else -->
4. **Database change.** Cust components don't deploy `.cre` files, so the new column needs a `.cdb` script. After generating the `-Cust.entity` (and `-Cust.storage` for an index), call `scaffold_cdb` for the entity: it builds the script from the generated `.cre` with only the columns and indexes the Cust layer adds, leaving out what existing `.cdb` files already create. Give the feature's name as `description`: when the feature already has a `.cdb`, the column goes into that file's block for the table instead of a new file. Review the result, and write it (`write=True`). The `marble-views-storage` skill explains the format.
<!-- end -->
5. **Other views.** The entity's own view gets the column automatically. If another view should show it (for example a join view a projection uses), add it with `@Override VIEW` in a `-Cust.views` file (`scaffold_cust_file kind=views`), listing only the new columns. Use `callers` on the entity or `find_examples` to find such views.
6. **Projection.** Find the projections that expose $entity (`unit`/`callers`) and read the `marble-projection` skill. A projection entity over $entity exposes new entity attributes automatically, but **not references**: every reference the projection needs, new or already in the Core entity, must be declared in an `@Override entity` in the `-Cust.projection` (for example to give the attribute a LOV). Also use `@Override entity` to change how the attribute behaves (label, editable). Generate the projection and check the attribute and any reference in its metadata (`generate_diff`).
7. **Client.** Read the `marble-client` skill. In the `-Cust.client` (`scaffold_cust_file kind=client` if there's none), `@Override` the group or list that should show it and add `field $attribute;` (or `lov` for a reference). Look at how the Core client declares that group or list first. `validate` and `generate` the client.
8. **Findings.** Run `findings` on every file you changed.
$rules
