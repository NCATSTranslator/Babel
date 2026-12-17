# PANTHER families

Babel takes every PANTHER family (`PANTHER.FAMILY:PTHR10003`) and subfamily
(`PANTHER.FAMILY:PTHR10003:SF112`) that has a human member, with its label, as `biolink:GeneFamily`
cliques of one identifier each. The handler is `src/datahandlers/pantherfamily.py`. PANTHER's
pathways (`PANTHER.PATHWAY`) are a separate download with their own version numbers, in
`src/datahandlers/pantherpathways.py`.

## Download

The source is one release's human sequence classification file, e.g.
<https://data.pantherdb.org/ftp/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/>`PTHR20.0_human`.
Babel tries `ftp.pantherdb.org` first and falls back to that HTTP mirror, since HPC nodes often
block FTP. The file has a row per human protein, with 11 tab-separated columns. Babel reads three:
the subfamily identifier (the family is the part before the colon), the family's name and the
subfamily's name.

`config.yaml: panther_family_version` names the release, and Babel downloads it from the release's
own directory. PANTHER also publishes the newest release under `current_release/`, but the file name
contains the version, so a file there disappears when the next release comes out.

## Moving to a new release

The network test `test_panther_family_version_is_current` fails when PANTHER has a newer release
than the one pinned. To move to it:

1. Run `uv run python docs/sources/PANTHER/scripts/compare_releases.py <old> <new>`. It should
   report no malformed rows, conflicting labels or empty labels. Anything else means the file's
   format has changed, and `pull_labels()` needs to change with it.
2. Set `panther_family_version`, and record the identifiers that stop normalizing in the pull
   request's `releases/unreleased/` file.
3. Check that the new release still has the identifiers in
   [`tests/babel_tests/1457.yaml`](../../../tests/babel_tests/1457.yaml), and replace any it has
   renumbered.

Only one release is loaded, so an identifier the new release drops stops normalizing, even where
PANTHER has only renumbered a subfamily.
[#25](https://github.com/NCATSTranslator/Babel/issues/25) asks Babel to include older releases too.

| | Kept | Relabelled, of those | Dropped | New |
|---|---|---|---|---|
| Families, 19.0 → 20.0 | 7,508 | 18 | 18 | 44 |
| Subfamilies, 19.0 → 20.0 | 17,273 | 977 | 1,341 | 1,457 |

1,200 of the dropped subfamilies have a label that 20.0 still uses, so most look renumbered rather
than removed: "SUPEROXIDE DISMUTASE [CU-ZN]" went from `PTHR10003:SF71` to `PTHR10003:SF112`.
