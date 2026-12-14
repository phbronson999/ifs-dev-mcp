Build a page in component **$component** for: $purpose

Work through these steps in order.

1. **Look up.** Read the `marble-projection` and `marble-client` skills, and the Build a Complete Feature note (`read_doc`). Use `find_examples` with file type `*.client` to find a Core page close to what you need, and copy its structure.
2. **Projection.** `scaffold_cust_file kind=projection name=<Name>Handling component=$component`. Add an `entityset` per entity or query the page shows. Entity attributes are exposed automatically; declare every reference the page needs (for LOVs and values through them) in an `@Override entity`, new or Core. Add actions and functions only for work the standard save/delete doesn't do.
3. **Implementation.** For actions or functions: `scaffold_cust_file kind=plsvc name=<Name>Handling`, one `<Name_In_Words>___` per action/function calling the entity's PL/SQL.
4. **Client.** `scaffold_cust_file kind=client name=<Name> component=$component projection=<Name>Handling`. Add the navigator entry, the page, and its groups, lists and commands, following the skill.
5. **Check it.** `validate` and `generate` the projection, the `.plsvc` and the client. Fix every error.
6. **Findings** on every file you created.
7. **Tell the developer** to deploy the projection, `.plsvc` and client, and to grant the projection to a permission set.
$rules
