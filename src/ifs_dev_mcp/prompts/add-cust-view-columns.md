Add columns to the view **$view**: $columns

Work through these steps in order.

1. **Look up.** `find $view` to find the view and the entity (LU) whose `.views` file defines it. Read the `marble-views-storage` skill. If the column belongs to the entity itself, add an entity attribute instead (the `add-cust-attribute` prompt): the entity's own view gets it automatically.
2. **File.** `scaffold_cust_file kind=views name=<the entity>` gives the `-Cust.views` file (and the `-Cust` model file the generator needs, if missing).
3. **Override.** Add `@Override VIEW $view IS SELECT ... ;` listing only the new columns, written against the base view's columns and table alias. Use `find_examples` with `@Override` and file type `*-Cust.views` to see real ones. A value from a component that may not be installed needs the skill's `$$IF ... $$ELSE ... $$END` form.
4. **Check it.** `validate`, then `generate_diff`: the new columns must appear in the merged view in the entity's `.apv`.
5. **Projection and client,** if users should see the columns: a projection query or entity over this view, then the client (the `marble-projection` and `marble-client` skills).
6. **Findings** on every file you changed.
$rules
