Add values to the enumeration **$enumeration**: $values

Work through these steps in order.

1. **Look up.** `unit $enumeration`: is it a Core enumeration (extend it with a `-Cust.enumeration`) or a Cust one (edit it)? Is it really an enumeration, or a lookup (an entity users maintain)? For a lookup, follow the `marble-entity` skill's Lookup section instead. Read the `marble-enumeration` skill, including its note on extending Core enumerations.
2. **Where it's used.** `callers $enumeration`: which entities store it, and which code tests its values (`DB_` constants, `Decode`, `Encode`)? New values may need handling there.
3. **File.** `scaffold_cust_file kind=enumeration name=$enumeration` gives the Cust file (or edit the existing one). Add one `<VALUE>` per new value with only `<NAME>` unless the db or client value must differ from the defaults the skill lists.
4. **Check it.** `validate`, then `generate_diff`: the new values must appear in the generated package's value lists.
5. **Code that branches on the value.** Update `-Cust.plsql` overrides, projections and clients that must treat the new values specially.
6. **Findings** on every file you changed.
$rules
