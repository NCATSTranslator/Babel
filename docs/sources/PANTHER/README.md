# PANTHER families and pathways

Babel takes every PANTHER family (`PANTHER.FAMILY:PTHR10003`) and subfamily
(`PANTHER.FAMILY:PTHR10003:SF112`) that has a human member, with its label, as `biolink:GeneFamily`
cliques of one identifier each. The handler is `src/datahandlers/pantherfamily.py`. PANTHER's
pathways are a separate download (see [Pathways](#pathways)).

## Download

The source is one release's human sequence classification file, e.g.
<https://data.pantherdb.org/ftp/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/>`PTHR20.0_human`.
Babel downloads it over HTTPS alone. PANTHER no longer serves FTP: `ftp.pantherdb.org` points at
Cloudflare's web proxy, which answers HTTP but not FTP, and `data.pantherdb.org` doesn't accept FTP
connections either (checked on 2026-12-17). The file has a row per human protein, with 11
tab-separated columns. Babel reads three: the subfamily identifier (the family is the part before
the colon), the family's name and the subfamily's name.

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

## Pathways

Babel takes every PANTHER pathway (`PANTHER.PATHWAY:P00005` "Angiogenesis") from one pathway
release's `SequenceAssociationPathway<version>.txt`, which has a row per protein in a pathway; only
the first two columns, the pathway's identifier and name, are read. The handler is
`src/datahandlers/pantherpathways.py`. Pathway releases have their own version numbers, so they have
their own pin, `config.yaml: panther_pathway_version`, and their own network test,
`test_panther_pathway_version_is_served_and_current`. They are pinned to a versioned directory for
the same reason as the families.

A release can appear outside the two directories first: PANTHER has had a `pathway3.6.9.tz` archive
beside them since October 2026, while `current_release/` still holds 3.6.8 (checked 2026-12-17).
Babel follows `current_release/`.
