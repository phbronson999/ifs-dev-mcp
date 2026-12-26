Create a new Cust entity **$name** in component **$component**: $purpose

Work through these steps in order.

1. **Look up.** Check that nothing similar exists: `find $name`, `search_docs` for the business concept. Read the `marble-entity` skill, and the `marble-enumeration` skill if it needs status values.
2. **Dependencies.** Decide which IFS components it references. The component's `deploy.ini` must list each one in `[Connections]` (STATIC for your own component's hard dependencies). Read the Dynamic Component Dependencies note (`read_doc`).
<!-- if value_lists=lookups -->
3. **Lookups first.** The user's `value_lists` preference: a new list of values it uses is a lookup entity, not an enumeration (the `marble-entity` skill's Lookup Entity section; read a real lookup with `find_examples` first). `scaffold_cust_file kind=lookup name=<Name> component=$component` writes the lookup skeleton (text key, `ClientValue`, `SeqNo`, validity `ActiveHiddenBlocked`) and a note with the `.ins` that seeds its values (plain `INSERT`s, with the real table and column names). When the lookup needs other attributes or references, use `scaffold_entity kind=lookup` with them instead: it gives the same lookup properties, validity and `.ins` note. Then `validate` and `generate` it, give it a table script as in step 6, and write the `.ins` next to the `.cdb`. Attributes that use it are typed `LOOKUP(<Name>)`. Use an enumeration only for a concrete reason.
<!-- else -->
3. **Enumerations first.** Any new enumeration it uses: `scaffold_cust_file kind=enumeration name=<Name> component=$component`, add the values, `validate` and `generate`.
<!-- end -->
4. **Entity.** `scaffold_entity name=$name component=$component` with the whole entity: the key attribute(s) first (flags `KMI-L` for a key the user enters, `K----` for one the server sets), then the other attributes, the references, and `states` only if the skill's States section fits the need. Review the XML it returns, then write it (`write=True`).
5. **Check it.** `validate`, then `generate`. Read the generated `.cre` (table, indexes, sequence) and `.api` (`read_generated`).
<!-- if cdb=per_entity -->
6. **Table script.** Cust components don't deploy `.cre` files: the table needs a `.cdb`. After generating the entity, call `scaffold_cdb` for it: it builds the script from the generated `.cre` (table, keys, indexes, sequences). Give a `description` that names this entity, not the feature: the user's `cdb` preference is one `.cdb` per entity change. Review the result, and write it (`write=True`). The `marble-views-storage` skill explains the format.
<!-- else -->
6. **Table script.** Cust components don't deploy `.cre` files: the table needs a `.cdb`. After generating the entity, call `scaffold_cdb` for it: it builds the script from the generated `.cre` (table, keys, indexes, sequences). Give the feature's name as `description`. A feature keeps one `.cdb`: when it adds several entities, pass them together in `entities`, and when the feature already has a `.cdb`, the new table is added to it. Review the result, and write it (`write=True`). The `marble-views-storage` skill explains the format.
<!-- end -->
7. **Business logic.** `scaffold_cust_file kind=plsql name=$name component=$component overrides=[...]` for validations (`Check_Insert___`, `Check_Update___`) or defaults (`Prepare_Insert___`). The signatures come from the entity's generated base, so generate the entity first. If the generator declares methods without a body (state-machine actions such as `Enter_<State>___`, conditions, custom reference checks), the `.plsql` is required: the scaffold adds a stub for each, to fill in. Read the `marble-plsql` skill. `validate` and `generate`.
8. **Projection and client,** if users need a screen: follow the `new-client-page` prompt. The projection exposes the entity's attributes, but its references only when declared in an `@Override entity`.
9. **Findings** on every file you created.
$rules
