Build a page in component **$component** for: $purpose

Work through these steps in order.

<!-- if ui_structure=fragments -->
The user's `ui_structure` preference: put the page in a fragment, included into an existing client and its projection, instead of a new projection and client.

1. **Look up.** Read the `marble-fragment`, `marble-projection` and `marble-client` skills, and the Build a Complete Feature note (`read_doc`). Find the client and projection of this feature area that the page belongs in (`find`, `unit`). If the area has none yet, create one projection and one client for it (`scaffold_cust_file kind=projection`, then `kind=client`) and include the fragment there. Use `find_examples` with file type `*.fragment` to find a Core fragment with a page close to what you need, and copy its structure.
2. **Fragment.** Write `<Name>-Cust.fragment` in the component's model folder from the `marble-fragment` skill's File Structure (`scaffold_cust_file kind=fragment name=<Name> component=$component` gives the header and sections). In PROJECTION FRAGMENTS, add an `entityset` per entity or query the page shows, and declare every reference the page needs (for LOVs and values through them). Add actions and functions only for work the standard save/delete doesn't do. In CLIENT FRAGMENTS, add the page and its groups, lists and commands, following the skills.
3. **Implementation.** Actions or functions in the fragment are implemented in `<Name>-Cust.plsvc`, named after the fragment, with one `<Name_In_Words>___` per action/function calling the entity's PL/SQL. `scaffold_cust_file kind=plsvc name=<Name> component=$component` gives the header.
4. **Include it.** Add `include fragment <Name>;` to both the client and its projection: each takes only its own section of the fragment. For a Core client and projection, put the lines in their `-Cust.client` and `-Cust.projection` (`scaffold_cust_file kind=client` or `kind=projection` with the Core name, if there's none yet). Add the navigator entry for the page in the client.
5. **Check it.** `validate` the fragment and the `.plsvc`, then `generate` the projection and client that include the fragment: generating the fragment or its `.plsvc` on its own produces nothing, since the fragment's code comes out with each projection and client that includes it. Fix every error.
6. **Findings** on every file you created or changed.
7. **Tell the developer** to deploy the projection and client that include the fragment (a fragment isn't deployed on its own: its code goes with each projection and client that includes it), and to grant a new projection to a permission set.
<!-- else -->
1. **Look up.** Read the `marble-projection` and `marble-client` skills, and the Build a Complete Feature note (`read_doc`). Use `find_examples` with file type `*.client` to find a Core page close to what you need, and copy its structure.
2. **Projection.** `scaffold_cust_file kind=projection name=<Name>Handling component=$component`. Add an `entityset` per entity or query the page shows. Entity attributes are exposed automatically; declare every reference the page needs (for LOVs and values through them) in an `@Override entity`, new or Core. Add actions and functions only for work the standard save/delete doesn't do.
3. **Implementation.** For actions or functions: `scaffold_cust_file kind=plsvc name=<Name>Handling`, one `<Name_In_Words>___` per action/function calling the entity's PL/SQL.
4. **Client.** `scaffold_cust_file kind=client name=<Name> component=$component projection=<Name>Handling`. Add the navigator entry, the page, and its groups, lists and commands, following the skill.
5. **Check it.** `validate` and `generate` the projection, the `.plsvc` and the client. Fix every error.
6. **Findings** on every file you created.
7. **Tell the developer** to deploy the projection, `.plsvc` and client, and to grant the projection to a permission set.
<!-- end -->
$rules
