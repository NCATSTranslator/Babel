# EFO disease classes joined by label

`build_efo_label_concord()` (in `src/createcompendia/diseasephenotype.py`, rule
`disease_efo_label_concord`) writes the `EFO_label` concord. This page records what it links and
how often EFO's own cross-references agree.

## Why a label match

EFO's disease classes are concorded through their `exactMatch`es only (see
[`../README.md`](../README.md)), and only a few dozen have one. Without this concord, the other
classes ship as single-identifier cliques, and about 700 of them carry a label that an existing
clique already has: [`EFO:0009025`](http://www.ebi.ac.uk/efo/EFO_0009025) "Bardet-Biedl syndrome 5"
beside `MONDO:0014434`, for instance. NameRes would then return both.

EFO's `hasDbXref` annotations often name the same disease, but Babel doesn't concord them for
disease classes, because some name a broader or related concept and merged unrelated cliques. So the
label is the signal, used with the rule and guards of GARD's label concord
([`../../GARD/label-matches/README.md`](../../GARD/label-matches/README.md)):

- Only EFO classes typed `biolink:Disease` that no other disease concord names are considered.
  Measurement and phenotype classes are left out: a measurement named like a disease is not that
  disease.
- Labels are compared case-insensitively against the vocabularies in
  `config.yaml: disease_efo_label_match_prefixes`, in priority order: MONDO, DOID, Orphanet, MeSH,
  NCIT, UMLS. The first vocabulary with a match decides, and a label two of its identifiers share is
  skipped.
- At most one row is written per EFO class. Each one joins a single-identifier clique to one
  existing clique, so this concord can never merge two existing cliques.
- A match listed in `input_data/efo_label_badxrefs.txt` isn't written (see
  ["Matches held back"](#matches-held-back)).

`EFO_label` runs just before `GARD_label` in `disease_concords`. Each one reads every concord ahead
of it.

## What it links

[`scripts/efo_label_match_report.py`](scripts/efo_label_match_report.py) runs the production
function over a finished build and checks each row against EFO's xrefs. Its output is in
[`efo_label_match_report.txt`](efo_label_match_report.txt), and every row is in
[`label-matches.csv`](label-matches.csv). The numbers here are from a local `disease` build of
2026-12-15 with EFO 3.96.0:

- Of EFO's 1,099 disease classes, 27 are placed by another concord.
- Of the remaining 1,072, 704 match a label. 14 of those matches are held back, and the other 690
  get a row: 187 to MONDO, 137 to MeSH, 125 to NCIT, 101 to UMLS, 90 to Orphanet and 50 to DOID.

In about 220 of the cliques they join, the EFO class becomes the preferred identifier, in place of a
UMLS or NCIT one. Those cliques have no MONDO, DOID, OMIM or Orphanet member, and the Biolink Model
lists EFO before UMLS and NCIT for `biolink:Disease`.

About 60 of the classes still share their name with a second clique. Each was joined to one of two
cliques that already had the same name (one from UMLS and one from Orphanet, for instance), and a
label match never merges existing cliques.

### Six cliques change type

Every class this concord joins is typed `biolink:Disease`. A clique with no MONDO, HP or MP term is
typed by a vote of its members, and `Disease` wins a tie (`classify_disease_clique()`), so one more
`Disease` vote can move a clique out of `PhenotypicFeature`. It does for six:

| EFO class | Joins |
|---|---|
| [`EFO:0006890`](http://www.ebi.ac.uk/efo/EFO_0006890) "fibrosis" | `MESH:D005355` |
| [`EFO:0009008`](http://www.ebi.ac.uk/efo/EFO_0009008) "Ovarian Hyperandrogenism" | `NCIT:C120146` |
| [`EFO:0009519`](http://www.ebi.ac.uk/efo/EFO_0009519) "device complication" | `NCIT:C78254` |
| [`EFO:0009574`](http://www.ebi.ac.uk/efo/EFO_0009574) "intoxication" | `NCIT:C28283` |
| [`EFO:0009714`](http://www.ebi.ac.uk/efo/EFO_0009714) "chronic disease" | `MESH:D002908` |
| [`EFO:0020914`](http://www.ebi.ac.uk/efo/EFO_0020914) "disorientation" | `UMLS:C0233407` |

EFO's vote is left to count like any other source's. Each is the same concept as the clique it
joins, and EFO does file it as a disease. Taking EFO out of the vote for these six would need a rule
that only this concord uses. "Disorientation" is the weakest of them, since it is a symptom. The
report lists every such clique, as `type_before` and `type_after` in the CSV.

## How often EFO's xrefs agree

For each row, the report asks whether the clique the target is in also holds one of the EFO class's
xref targets:

| Verdict | Rows |
|---|---|
| Agrees: the target's clique holds one of the class's xref targets | 606 |
| Disagrees: the class's xrefs are all in other cliques | 22 |
| No xref of the class is in the build | 56 |
| The target is in no compendium | 6 |

So 606 of the 628 rows that can be checked agree, or 96.5%. The six whose target is in no compendium
are DOID terms in HP-led cliques, such as `DOID:1824` "status epilepticus". Biolink doesn't
register DOID for `PhenotypicFeature`, so the DOID term isn't written. The EFO class joins that
phenotype clique, where its xref to the HP term already points.

Agreement doesn't show that the clique itself is right. If another source has already merged two
concepts, the target and EFO's xref can both be in the merged clique. The next section covers those.

### Matches held back

In 185 of the 704 matches, the target's clique has a different name from the EFO class. The report
finds the shortest chain of concord rows from the target to the clique's preferred identifier
(`link` in the CSV), and that sorts them:

- **In 124, one source maps the two directly**, nearly always as MONDO's `skos:exactMatch`:
  `MESH:D001206` "Ascorbic Acid Deficiency" to `MONDO:0009412` "scurvy". These are kept. A few are
  loose, such as `DOID:0050144` "Kartagener syndrome" to `MONDO:0016575` "primary ciliary
  dyskinesia", but that is MONDO's decision about the concept, and correcting it here for EFO alone
  would leave DOID's term behind.
- **In the other 61, the link goes through a third identifier**, which is how unrelated concepts get
  merged. All 61 were read through, and the doubtful ones compared with EFO's definitions and the
  UMLS and DOID records. 47 are the same concept under another name,
  or a distinction UMLS or OMIM doesn't make, and are kept.
- **14 are another concept, and are held back** by a row in
  [`input_data/efo_label_badxrefs.txt`](../../../../input_data/efo_label_badxrefs.txt), which gives
  the faulty link for each. `MESH:D000783` "Aneurysm" is in the clique of `MONDO:0005385` "vascular
  disorder", because `DOID:178` "vascular disease" has it as an xref. Without the row,
  [`EFO:0009659`](http://www.ebi.ac.uk/efo/EFO_0009659) "aneurysm" would normalize to "vascular
  disorder".

A class held back keeps a clique of its own, beside one that wrongly holds its namesake. That is the
smaller error, but the merge itself is still there for `MESH:D000783` and the others. Finding and
fixing those is [#1032](https://github.com/NCATSTranslator/Babel/issues/1032),
[#1064](https://github.com/NCATSTranslator/Babel/issues/1064) and
[#1066](https://github.com/NCATSTranslator/Babel/issues/1066). Once one is fixed, remove its row
here.

When a later run lists an indirectly linked row that isn't one of the 47, read its `link`. If the
clique is for another concept, add the match to `efo_label_badxrefs.txt`.

### The disagreements, reviewed

All 22 were reviewed against EFO's definitions, and in each the label match is at least as good as
the xref:

- **In 10, EFO's xref names an Orphanet term with a different label, and UMLS has a concept with
  EFO's exact name.** [`EFO:0700057`](http://www.ebi.ac.uk/efo/EFO_0700057) "autosomal dominant
  secondary polycythemia" joins the UMLS concept with that name, while its xref is to Orphanet's
  "Autosomal dominant secondary erythrocytosis". The UMLS and Orphanet terms were already in
  separate cliques.
- **In the other 12, the xref names something broader, narrower or merely related.**
  [`EFO:0004278`](http://www.ebi.ac.uk/efo/EFO_0004278) "sudden cardiac arrest" joins
  `MONDO:0100511` "sudden cardiac arrest", while its xrefs are in the cliques of "cardiac conduction
  defect" and two inherited forms. The closest call is
  [`EFO:1001261`](http://www.ebi.ac.uk/efo/EFO_1001261) "Alien Hand Syndrome", which joins the UMLS
  concept with that name rather than `HP:0032506` "Alien limb phenomenon".

The same review found four label matches that were wrong, each corrected outside this concord:

| EFO class | What the label matched | Where it belongs | Corrected in |
|---|---|---|---|
| [`EFO:1001466`](http://www.ebi.ac.uk/efo/EFO_1001466) "Graves ophthalmopathy" | `DOID:0081120`, which MONDO maps to the euthyroid form | `MONDO:0001509` "endocrine exophthalmos" | `input_data/mondo_badxrefs.txt` ([#1427](https://github.com/NCATSTranslator/Babel/issues/1427)) |
| [`EFO:1000137`](http://www.ebi.ac.uk/efo/EFO_1000137) "Borderline Ovarian Endometrioid Tumor" | `NCIT:C179251`, the parent of the concept EFO describes | `NCIT:C7983` | `input_data/manual_concords/disease.txt` ([#1429](https://github.com/NCATSTranslator/Babel/issues/1429)) |
| [`EFO:0009020`](http://www.ebi.ac.uk/efo/EFO_0009020) "Aymé-Gripp syndrome" | `ORDO:Orphanet_1272`, which MONDO maps to "Fine-Lubinsky syndrome" | `MONDO:0010992` "Ayme-Gripp syndrome" | `input_data/manual_concords/disease.txt` ([#1428](https://github.com/NCATSTranslator/Babel/issues/1428)) |
| [`EFO:0700100`](http://www.ebi.ac.uk/efo/EFO_0700100) "vascular anomaly", which covers tumors too | `UMLS:C0158570`, which UMLS uses for "vascular malformation" as well | `ORDO:Orphanet_68419` "Rare vascular anomaly" | `input_data/manual_concords/disease.txt` ([#1430](https://github.com/NCATSTranslator/Babel/issues/1430)) |

When a later run lists a disagreement that isn't covered here, compare EFO's definition with both
cliques. If the label match is wrong, a row in `input_data/manual_concords/disease.txt` places the
class and keeps this concord from considering it.

## Regenerating

```bash
uv run python docs/sources/EFO/label-matches/scripts/efo_label_match_report.py \
    --intermediate-dir babel_outputs/intermediate --download-dir babel_downloads \
    --compendia-dir babel_outputs/compendia > docs/sources/EFO/label-matches/efo_label_match_report.txt
```

The build has to have run the disease pipeline
(`uv run snakemake --cores 4 babel_outputs/compendia/Disease.txt`): the script reads
`intermediate/disease/ids` and `concords`, `intermediate/umls/mesh_ownership.tsv`,
`babel_downloads/<PREFIX>/labels` and `EFO/efo.owl`, and the `Disease` and `PhenotypicFeature`
compendia.
