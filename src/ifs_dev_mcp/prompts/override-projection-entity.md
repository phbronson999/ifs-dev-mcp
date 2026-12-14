Change the entity **$entity** in the projection **$projection**: $change

Work through these steps in order.

1. **Look up.** `unit $projection` shows the Core projection and any `-Cust.projection`. Read how the Core projection declares $entity (`read_doc` / the Core file path from `unit`). Read the `marble-projection` skill.
2. **File.** `scaffold_cust_file kind=projection name=$projection` if there's no `-Cust.projection` yet.
3. **Override.** Add `@Override entity $entity { ... }` with only what you change: attribute properties, new attributes with `fetch`, `crud`, actions. Entity attributes are exposed automatically, but **references never are**: declare every reference the projection needs, including ones that already exist on the Core entity, as `reference <Name>Ref(<Attr>) to <Target>(<Key>);` in the override. Arrays work the same way. Use `find_examples` with file type `*-Cust.projection` to see real overrides.
4. **Implementation.** New actions or functions need a `-Cust.plsvc` (`scaffold_cust_file kind=plsvc name=$projection`), with one `<Name_In_Words>___` method each; read the `marble-plsql` skill's `.plsvc` section.
5. **Check it.** `validate`, then `generate_diff` on the projection: the change must show in its metadata and `.plsvc` output.
6. **Client.** If the change should be visible, update the `-Cust.client` (the `marble-client` skill).
7. **Findings** on every file you changed.
$rules
