# DOID's ICD-10 cross-references keep the `ICD10CM:` spelling

DOID writes its ICD-10 cross-references as `ICD10CM:` (3,704 of them in the 2026-11-30 release),
and so does MONDO. `config.yaml: disease_xref_prefixes[DOID]` has no `ICD10CM` entry, so `norm()`
leaves DOID's spelling as it is, and the two sources' codes meet. The comment on that block says
why, and [issue #1033](https://github.com/NCATSTranslator/Babel/issues/1033) is the wider question
of the ICD spellings.

The Biolink Model registers both `ICD10` and `ICD10CM` for `biolink:Disease` (since 4.6.0), as two
vocabularies: `ICD10` expands to the WHO ICD-10 browser, and `ICD10CM` to ICD-10-CM, the United
States' clinical modification of it. ICD-10-CM extends WHO ICD-10 with longer codes, such as
[`ICD10CM:D47.01`](https://bioregistry.io/icd10cm:D47.01) "Cutaneous mastocytosis", that WHO
ICD-10 doesn't have. Renaming DOID's codes to `ICD10:` would put those codes under the WHO prefix,
which doesn't have them, and would keep DOID's codes apart from MONDO's.

`ICD10CM` is in `DOID_ICD_XREF_PREFIXES` (`src/createcompendia/diseasephenotype.py`), so DOID's
scoped overuse filter drops the codes that several DOID terms cite, as it did under `ICD10`.

## What the change does to the cliques

[`replay.txt`](replay.txt) is the output of
[`scripts/replay_icd10cm.py`](scripts/replay_icd10cm.py), which replays the disease cliques with
DOID's codes spelled each way. Its inputs were a local `disease` build of 2026-12-02 (DOID
2026-11-30), brought up to the code of 2026-12-19 by
`docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py`.

- **No clique merges or splits.** Both sides have 444,789 cliques with the same non-ICD members.

- **1,298 codes are cited by both sources**, out of the 2,236 DOID codes with one claimant. For
  1,232 of them, DOID's term and MONDO's term were already in one clique, which carried the code
  twice, once in each spelling, and now carries it once.

- **For the other 66, DOID and MONDO cite the code from terms in different cliques.** For example,
  `ICD10CM:A27.0` is cited by [`DOID:2297`](http://purl.obolibrary.org/obo/DOID_2297)
  "leptospirosis" and [`MONDO:0043004`](http://purl.obolibrary.org/obo/MONDO_0043004) "Weil's
  disease". `glom()` never puts two MONDO or two DOID identifiers in one clique, so the code can't
  merge them: it joins the clique `glom()` reaches first (MONDO's for 63 codes, DOID's for 3), and
  the other clique loses it. Before, each of those cliques held the code, one as `ICD10:` and the
  other as `ICD10CM:`, so the same code named two diseases.

- **ICD-10 members of the cliques**:

  | | `ICD10` | `ICD10CM` |
  | --- | --- | --- |
  | before | 2,293 | 2,012 |
  | after | 67 | 2,956 |

  The 67 `ICD10:` members left come from EFO and HP, which write WHO-shaped codes. Whether those
  should meet the `ICD10CM:` ones is part of
  [issue #1033](https://github.com/NCATSTranslator/Babel/issues/1033). Before the change, 550 of
  the `ICD10:` members were codes with two or more characters after the dot, which only ICD-10-CM
  has; after it, none are.

A consumer that looked up a DOID-derived code as `ICD10:<code>` gets nothing back after this
change, and has to ask for `ICD10CM:<code>`. 2026jul22 shipped 2,483 `ICD10:` identifiers.

## Regenerating

```bash
uv run python docs/sources/DOID/icd10cm/scripts/replay_icd10cm.py <intermediate> \
    --labels babel_downloads > docs/sources/DOID/icd10cm/replay.txt
```

`<intermediate>` must hold `disease/concords/` and `disease/ids/` written by current code (and,
optionally, `umls/mesh_ownership.tsv`). Its `concords/DOID` can be in either spelling: the script
writes both. Run `assemble_current_inputs.py` over an older build first. The replay takes about 15
seconds.
