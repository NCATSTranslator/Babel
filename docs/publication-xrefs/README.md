# Publication xrefs

**Nothing is equivalent to a publication except another publication.** Ontologies cite the paper a
term was curated from as `oboInOwl:hasDbXref`, in the same shape as a mapping, and every concord row
reaches `glom()` as an equivalence assertion whatever the source meant by it. So a concord row
with a publication on one side and anything else on the other always says something false: that a
disease, phenotype or process *is* a paper.

The DuckDB check `publication_xrefs`
([`publication_xrefs.yaml`](../../src/reports/duckdb_checks/publication_xrefs.yaml)) fails the build
on any such row. Its `description` says what it returns, and
[`../DuckDBChecks.md`](../DuckDBChecks.md) how checks run. What counts as a publication is defined
once, in `src/utils/publication_prefixes.py`, for the check and the exclusions below: the prefixes
in `PUBLICATION_XREF_PREFIXES`, in any case, and the web addresses in `PUBLICATION_URL_PATTERNS`.

## Fixing a failure

Drop the publication prefixes where the concord is written, as these do:

| Concord | Exclusion | Record |
|---|---|---|
| `disease/concords/EFO` | `diseasephenotype.EFO_EXCLUDED_XREF_PREFIXES` | [`../sources/EFO/pmid-xrefs/`](../sources/EFO/pmid-xrefs/README.md) ([#1199](https://github.com/NCATSTranslator/Babel/issues/1199)) |
| `disease/concords/HP` | `diseasephenotype.HP_XREF_IGNORE_PREFIXES` | [`../sources/HP/pmid-xrefs/`](../sources/HP/pmid-xrefs/README.md) ([#1201](https://github.com/NCATSTranslator/Babel/issues/1201)) |
| `process/concords/GO` | `processactivitypathway.GO_XREF_IGNORE_PREFIXES` | [`../sources/GO/publication-xrefs.md`](../sources/GO/publication-xrefs.md) |
| `anatomy/concords/UBERON`, `GO` and `EMAPA` | `anatomy.ANATOMY_OBO_IGNORE_LIST` | None: 2026jul22's list named only `PMID` and `HTTP`, and its concords have no such rows |

Naming the prefixes is enough to drop the web addresses too: both of the functions below read a
publication's address as the prefix it stands for (`publication_url_prefix()`), so a list with `DOI`
in it also drops `https://doi.org/…`. For an `ubergraph.build_sets()` concord that is its
`ignore_list` (upper-case entries, since it compares upper-cased prefixes); for a source with its
own handler, its exclusion argument. Before dropping, record the rows and check what dropping them
does to cliques — each record above has a replay or an argument for why none is needed. If an issue
accepts a row for now, exclude it in the check itself
([`../DuckDBChecks.md`](../DuckDBChecks.md#writing-a-check)).

## What the check can't see

A paper cited by its publisher's own page (`https://www.nature.com/articles/…`) looks like any other
web address, so it isn't reported. 2026jul22 has none: the check's patterns cover every web address
of a paper in that build's concords. If a source starts citing papers at another site, add the site
to `PUBLICATION_URL_PATTERNS`, which changes the check and every exclusion together.

## What 2026jul22 contained

[`publication_xrefs-2026jul22.tsv`](publication_xrefs-2026jul22.tsv) is the check's result over the
2026jul22 build, which was made before these exclusions: 6,114 concord rows. That is a
Translator-only build, so ask the maintainer for a copy of its `duckdb/Concord.parquet`.

| Concord | Rows | Example |
|---|---|---|
| `disease/concords/EFO` | 6,110 (6,105 PMID, 1 doi, 4 web addresses) | `EFO:0010817` → `PMID:32546850` |
| `disease/concords/HP` | 2 | `HP:0032417` "Periglomerular fibrosis" → `PMID:32866505` |
| `process/concords/GO` | 2 | `GO:0052165` → `PMID:28805743` |

None had merged two cliques: an overuse filter removed the papers several terms of one source cite,
and `write_compendium()` dropped the rest, since no class those compendia hold registers a
publication prefix. But the first paper two sources both cited would have merged their cliques
through it, with nothing in the build to say so.

To run it over another build that has a `Concord.parquet` (about a minute from a local copy of
2026jul22, with the result in `publication_xrefs.tsv` in the `--out` directory):

```bash
uv run babel-duckdb-checks <build> --check publication_xrefs --out data/duckdb-checks/<build>
```

The result is counts and examples. To list every row, query the `Concord.parquet` with the same
definition of a publication:

```bash
uv run python -c '
import duckdb
from src.utils.publication_prefixes import is_publication_sql as pub
duckdb.sql(f"""SELECT * FROM "<build>/duckdb/Concord.parquet"
               WHERE {pub("subj")} != {pub("obj")}""").write_csv("publication_xrefs.tsv", sep="\t")'
```
