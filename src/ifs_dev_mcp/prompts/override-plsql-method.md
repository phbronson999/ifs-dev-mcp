Override **$method** in **$unit**: $goal

Work through these steps in order.

1. **Look up.** Read the `marble-plsql` skill, especially its hook table: is **$method** the right place for this goal? `trace $unit.$method` shows what it does today, `callers` who calls it, and `find` whether Cust code already overrides it.
2. **Stub.** `scaffold_cust_file kind=plsql name=$unit overrides=[$method]` gives the stub with the exact signature from the layer below, `@Override` and `super(...)`, in the right section. If `$unit-Cust.plsql` exists, paste only the stub into it; if the method is already overridden there, change that override instead. The scaffold also gives the `-Cust` model file the generator needs if it's missing.
3. **Logic.** Write the logic before or after `super`, as the skill's hook table says. Raise errors with `Error_SYS`, read and change `attr_` with `Client_SYS`, and check for changes with the indicator record, as in the skill. Calls into another component must follow the skill's Optional Components rules and the component's `deploy.ini`.
4. **Check it.** `generate` (it syntax-checks first; an error points at or a little past the mistake). Then `generate_diff`: your code must appear in the merged `.apy` next to the base method, traced as `(Cust)`.
5. **Findings** on the file (`CONNECTION_MISSING`, `DYNAMIC_NOT_GUARDED`).
$rules
