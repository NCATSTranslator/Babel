# EFO's publication xrefs are citations, not equivalences

EFO records the paper a term was curated from as a class-level `oboInOwl:hasDbXref`, in exactly
the shape it uses for a mapping. EFO 3.95.0's `efo.owl` has, for
[`EFO:0020008`](http://www.ebi.ac.uk/efo/EFO_0020008) "campesterol measurement":

```xml
<oboInOwl:hasDbXref>PMID:11432711</oboInOwl:hasDbXref>
```

and for [`EFO:0007836`](http://www.ebi.ac.uk/efo/EFO_0007836) "coenzyme Q10 measurement",
`<oboInOwl:hasDbXref>PMID:27149984 </oboInOwl:hasDbXref>`. One term,
[`EFO:0011031`](http://www.ebi.ac.uk/efo/EFO_0011031) "intestinal permeability measurement", cites
its paper twice, as `PMID:31251335` and as `doi:10.1111/nmo.12871`. None is the same thing as the
publication it cites. But `efo.make_concords()` wrote every hasDbXref target into `concords/EFO`,
and every concord row reaches `glom()` as an equivalence assertion, so each such row claimed that a
measurement or phenotype *is* a paper.

## What Babel does

`diseasephenotype.EFO_EXCLUDED_XREF_PREFIXES` includes `PUBLICATION_XREF_PREFIXES` — Babel's `PMID`,
`PMC` and `doi`, plus `PMCID`, PubMed Central's other spelling — so `efo.make_concords()` drops
these rows where the concord is built, alongside EFO's xrefs to MP. HP's citations are dropped with
the same list ([`../../HP/pmid-xrefs/README.md`](../../HP/pmid-xrefs/README.md)). It is a
categorical exclusion, not an overuse rule, because no row naming a publication could be an
equivalence however few terms cite the paper (see [`../../AGENTS.md`](../../AGENTS.md), "Overuse
filtering or a prefix exclusion?").

## What it changes

Measured on EFO 3.95.0 and a disease build of 2026-12-02 by
[`scripts/replay_drop_pmid_xrefs.py`](scripts/replay_drop_pmid_xrefs.py), which replays the
production `compute_cliques_for_impact_report()` with and without the publication rows. It reads the
concords in `config.yaml`'s order, as a build does. Its output is
[`replay_drop_pmid_xrefs.txt`](replay_drop_pmid_xrefs.txt).

- `concords/EFO` loses 6,105 of its 9,769 rows: 6,104 naming 408 PMIDs, and one doi. None names a
  PMC or PMCID identifier. 6,080 of them are on measurement classes and the other 25 on phenotype
  classes; disease classes are concorded through `exactMatch` only, so they never wrote any.
- Nine papers account for 4,847 of those rows, all on measurements of a protein, a lipid or another
  small molecule: [`PMID:29875488`](http://www.ncbi.nlm.nih.gov/pubmed/29875488) alone is cited by
  1,956 classes, from `EFO:0010232` "osteocalcin measurement" on. At the other end, 280 publications
  are named by one class each. The replay's output has the full spread.
- **No clique changes**, out of 444,785. The 129 PMIDs named by more than one row were already
  removed by the unscoped overuse filter on `concords/EFO`. The other 279, and the doi, did reach
  `glom()` as clique members, but each joined only its own EFO term, and `write_compendium()` drops
  it, since no disease or phenotype class registers these prefixes.

So the defect was latent. It would have turned real the first time a paper that EFO cites once was
also named by another disease concord: `glom()` would merge the two cliques through the paper.

## What is still open

**Papers cited by URL.** The exclusion matches CURIE prefixes, and four rows name a paper by its web
address instead: `EFO:0600081`, `EFO:0600082` and `EFO:0600085` →
`https://doi.org/10.1101/2021.09.02.21262942`, and `EFO:0009961` →
`https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3083884/`. They are still written. No other disease
source names either URL, and `write_compendium()` drops `https:` members, which no class registers.

**Other namespaces.** The replay's first section tabulates everything else EFO's hasDbXref points
at, and several namespaces have the same shape: measurement terms xref the analyte they measure
(2,560 `uniprot` rows, plus `HMDB`, `PubChem`, `CAS` and `T3DB`), and a few xref their curator
(`ORCID`). None is an equivalence, so each is a candidate for the same exclusion. They are left for
a separate change, [#1200](https://github.com/NCATSTranslator/Babel/issues/1200), because some of
EFO's other unusual namespaces look like genuine equivalences and need checking before anything is
dropped, such as `CMO` (a measurement to a measurement). An allowlist there, as MP has, would also
drop the URLs.

**Measurements that share a clique with a disease.** The replay's last section lists them. No
exclusion by prefix can catch a wrong one, such as
[`EFO:0803536`](http://www.ebi.ac.uk/efo/EFO_0803536) "multiple sclerosis symptom measurement" →
`MONDO:0005301` "multiple sclerosis", since EFO's good mappings use the same prefixes. It needs a
bad-xrefs row of its own ([#1461](https://github.com/NCATSTranslator/Babel/pull/1461)).

## Re-running

The replay needs a `concords/EFO` that still has its publication rows, which no build with this
exclusion does. [`scripts/assemble_current_inputs.py`](scripts/assemble_current_inputs.py) makes one
from any finished disease build and the `babel_downloads/` it read: it rebuilds the EFO files from
`efo.owl` with the production code, excluding only MP.

```bash
uv run python docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py \
  babel_outputs/intermediate babel_downloads data/efo-pmid-xrefs/current
uv run python docs/sources/EFO/pmid-xrefs/scripts/replay_drop_pmid_xrefs.py \
  data/efo-pmid-xrefs/current > docs/sources/EFO/pmid-xrefs/replay_drop_pmid_xrefs.txt
```

To see every row, not the summary, run `uv run babel-overused-xrefs` over the assembled
`concords/EFO` with `--min-subjects 1 --target-prefixes PMID,PMC,PMCID,DOI`. That list isn't
committed: no citation can be an equivalence, so there is no row in it to judge.
