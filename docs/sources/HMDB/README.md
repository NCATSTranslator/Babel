# HMDB

`src/datahandlers/hmdb.py` streams `hmdb_metabolites.xml` and writes each metabolite's `<name>`,
`<synonym>`s and `<smiles>` to the `labels`, `synonyms` and `smiles` TSVs.

## Metabolite field shapes

[`analyze_metabolite_fields.py`](./analyze_metabolite_fields.py) streams the whole dump the same
way and counts, per field, empty values and values containing a tab, newline, carriage return or
leading/trailing whitespace. Its output for HMDB 5.0 (the zip downloaded 2026-11-23) is
[`metabolite_field_counts.json`](./metabolite_field_counts.json):

- All 217,920 children of `<hmdb>` are `<metabolite>`.
- 24 metabolites have an empty `<smiles/>`; no `<name>` or `<synonym>` is empty.
- No value contains a tab or line break.

The handler relies on these counts. It skips empty elements instead of writing the string `None`.
It raises on a tab or line break, since none occur today and either would split a TSV row, and on
any child of `<hmdb>` other than `<metabolite>`, since that would mean the dump's layout changed.
Re-run the script when HMDB publishes a new version.
