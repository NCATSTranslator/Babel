# What sorting the Parquet exports does to a CURIE lookup

`export_compendia_to_parquet()` (`src/exporters/duckdb_exporters.py`) sorts `Edge.parquet` and
`Node.parquet` by `curie`, and `Clique.parquet` by `clique_leader`
([#1374](https://github.com/NCATSTranslator/Babel/issues/1374)).
[`scripts/measure_lookup_reads.py`](scripts/measure_lookup_reads.py) measures what that changes: it
sorts a copy of an exported file and counts the reads, and the bytes, that DuckDB needs for the same
lookups in each. Over HTTP every read is a range request, so those counts decide how long a lookup
in a published build takes. How to query the files is in
[`DataFormats.md`](../DataFormats.md#looking-up-curies-quickly).

## Findings

- **Looking up one CURIE with `=` reads a few megabytes**, where it read up to 3.5 GB of
  SmallMolecule's tables.
- **Before DuckDB 2.0, `IN` is only as good for short prefixes.** DuckDB 1.5.6 compares the first 8
  characters when it uses an `IN` list to skip row groups, so it reads every row group holding the
  prefix of a `PUBCHEM.COMPOUND:` or `NCBIGene:` CURIE. `=` compares the whole string, so one `=`
  per CURIE, joined with `UNION ALL`, stays fast. DuckDB 2.0.0 and 2.0.1 don't have the problem,
  even on a file 1.5.6 wrote: for two `PUBCHEM.COMPOUND:` CURIEs in SmallMolecule's sorted
  `Edge.parquet`, `IN` takes 21,939 reads and 1,080 MB with 1.5.6, and 4 reads and 4.3 MB with
  2.0.1.
- **Listing a clique's identifiers by `clique_leader` can get slower.** In compendium order a
  clique's rows are together, and a leader that sorts early, such as a `CHEBI:` one, is in a part of
  the file DuckDB can find: 50 MB for `CHEBI:28939`, against 1.6 GB once sorted by `curie`. A file
  can only be sorted one way, and finding a CURIE's clique is what `Edge.parquet` is mainly for.
- **SmallMolecule's files get smaller**, because similar CURIEs compress well side by side: by 15%
  for `Edge.parquet` against compendium order, and by 27% to 42% for the three files against
  2026jul22's order. Gene's `Edge.parquet` grows by 4%.
- **The sorts are cheap** beside the rest of the export, which took over two hours for SmallMolecule
  on 2026jul22: under two minutes each on a laptop, with a 16 GB memory limit.

## Results

Measured with DuckDB 1.5.6 on an Apple Silicon laptop, over the files 2026jul22 exported.

2026jul22 wrote its cliques in no particular order. Builds after it write most compendia in the
order of each clique's smallest CURIE, which already lets DuckDB skip some row groups. The tables
marked "compendium order" put the file in that order first (`--compendium-order`), so their "before"
columns are what the next build would have exported without the sort. Their peak memory includes
that step.

### SmallMolecule `Edge.parquet`, compendium order

- Rows: 231,673,258
- Sort by `curie`: 67 s, 17.0 GB peak RSS (16GB limit, 4 threads)
- File size: 4.39 GB before, 3.72 GB after

| Lookup | Rows | Reads before | MB before | Reads after | MB after |
|---|--:|--:|--:|--:|--:|
| `curie = 'CHEBI:28939'` | 1 | 237 | 150.5 | 27 | 2.9 |
| `curie = 'UNII:2SPH1IMO2V'` | 1 | 3,435 | 2,611.3 | 27 | 3.8 |
| `curie = 'PUBCHEM.COMPOUND:5957'` | 1 | 3,797 | 2,888.2 | 27 | 2.9 |
| `curie = 'PUBCHEM.COMPOUND:2244'` | 1 | 3,797 | 2,888.2 | 27 | 2.9 |
| `curie IN ('CHEBI:28939', 'UNII:2SPH1IMO2V')` | 2 | 40,923 | 3,969.1 | 51 | 4.9 |
| `curie IN ('UNII:2SPH1IMO2V', 'PUBCHEM.COMPOUND:5957')` | 2 | 45,267 | 4,393.9 | 21,963 | 1,082.1 |
| `curie IN ('PUBCHEM.COMPOUND:5957', 'PUBCHEM.COMPOUND:2244')` | 2 | 45,267 | 4,393.9 | 21,939 | 1,080.0 |
| `=` for each of the 4, with `UNION ALL` | 4 | 11,266 | 8,538.1 | 108 | 12.4 |
| `clique_leader = 'CHEBI:28939'` | 17 | 233 | 50.4 | 3,991 | 1,596.8 |

### Gene `Edge.parquet`, compendium order

- Rows: 88,740,328
- Sort by `curie`: 8 s, 18.8 GB peak RSS (16GB limit, 4 threads)
- File size: 0.85 GB before, 0.88 GB after

| Lookup | Rows | Reads before | MB before | Reads after | MB after |
|---|--:|--:|--:|--:|--:|
| `curie = 'NCBIGene:2538'` | 1 | 471 | 138.5 | 27 | 1.8 |
| `curie = 'NCBIGene:1017'` | 1 | 545 | 156.4 | 27 | 1.8 |
| `curie = 'ENSEMBL:ENSG00000131482'` | 1 | 137 | 36.8 | 27 | 1.9 |
| `curie IN ('NCBIGene:2538', 'NCBIGene:1017')` | 2 | 17,211 | 848.2 | 13,731 | 688.4 |
| `curie IN ('NCBIGene:1017', 'ENSEMBL:ENSG00000131482')` | 2 | 17,259 | 850.7 | 17,115 | 868.9 |
| `=` for each of the 3, with `UNION ALL` | 3 | 1,153 | 331.7 | 81 | 5.4 |

### SmallMolecule `Edge.parquet`, as 2026jul22 exported it

- Rows: 231,673,258
- Sort by `curie`: 79 s, 10.4 GB peak RSS (16GB limit, 4 threads)
- File size: 5.07 GB before, 3.72 GB after

| Lookup | Rows | Reads before | MB before | Reads after | MB after |
|---|--:|--:|--:|--:|--:|
| `curie = 'CHEBI:28939'` | 1 | 3,787 | 3,502.3 | 27 | 2.9 |
| `curie = 'UNII:2SPH1IMO2V'` | 1 | 3,787 | 3,502.3 | 27 | 3.8 |
| `curie = 'PUBCHEM.COMPOUND:5957'` | 1 | 3,787 | 3,502.3 | 27 | 2.9 |
| `curie = 'PUBCHEM.COMPOUND:2244'` | 1 | 3,787 | 3,502.3 | 27 | 2.9 |
| `curie IN ('CHEBI:28939', 'UNII:2SPH1IMO2V')` | 2 | 37,663 | 5,076.6 | 51 | 4.9 |
| `curie IN ('UNII:2SPH1IMO2V', 'PUBCHEM.COMPOUND:5957')` | 2 | 37,663 | 5,076.6 | 21,963 | 1,082.1 |
| `curie IN ('PUBCHEM.COMPOUND:5957', 'PUBCHEM.COMPOUND:2244')` | 2 | 37,663 | 5,076.6 | 21,939 | 1,080.0 |
| `=` for each of the 4, with `UNION ALL` | 4 | 15,148 | 14,009.0 | 108 | 12.4 |
| `clique_leader = 'CHEBI:28939'` | 17 | 3,787 | 1,547.1 | 3,991 | 1,596.8 |

### SmallMolecule `Clique.parquet`, as 2026jul22 exported it

- Rows: 112,039,197
- Sort by `clique_leader`: 43 s, 11.3 GB peak RSS (16GB limit, 4 threads)
- File size: 5.91 GB before, 3.42 GB after

| Lookup | Rows | Reads before | MB before | Reads after | MB after |
|---|--:|--:|--:|--:|--:|
| `clique_leader = 'CHEBI:28939'` | 1 | 1,839 | 1,060.4 | 23 | 2.4 |
| `clique_leader = 'UNII:2SPH1IMO2V'` | 1 | 1,839 | 1,060.4 | 21 | 3.9 |
| `clique_leader = 'CHEBI:15422'` | 1 | 1,839 | 1,060.4 | 23 | 3.8 |
| `clique_leader = 'CHEBI:15365'` | 1 | 1,839 | 1,060.4 | 23 | 3.8 |
| `clique_leader IN ('CHEBI:28939', 'UNII:2SPH1IMO2V')` | 2 | 14,579 | 5,908.9 | 41 | 5.4 |
| `clique_leader IN ('UNII:2SPH1IMO2V', 'CHEBI:15422')` | 2 | 14,579 | 5,908.9 | 41 | 6.8 |
| `clique_leader IN ('CHEBI:15422', 'CHEBI:15365')` | 2 | 14,579 | 5,908.9 | 23 | 3.8 |
| `=` for each of the 4, with `UNION ALL` | 4 | 7,356 | 4,241.7 | 90 | 14.0 |

### SmallMolecule `Node.parquet`, as 2026jul22 exported it

- Rows: 231,673,258
- Sort by `curie`: 97 s, 11.9 GB peak RSS (16GB limit, 4 threads)
- File size: 13.34 GB before, 7.88 GB after

| Lookup | Rows | Reads before | MB before | Reads after | MB after |
|---|--:|--:|--:|--:|--:|
| `curie = 'CHEBI:28939'` | 1 | 3,789 | 3,508.0 | 23 | 8.2 |
| `curie = 'UNII:2SPH1IMO2V'` | 1 | 3,789 | 3,508.0 | 21 | 7.0 |
| `curie = 'PUBCHEM.COMPOUND:5957'` | 1 | 3,789 | 3,508.0 | 21 | 8.9 |
| `curie = 'PUBCHEM.COMPOUND:2244'` | 1 | 3,789 | 3,508.0 | 21 | 7.6 |
| `curie IN ('CHEBI:28939', 'UNII:2SPH1IMO2V')` | 2 | 30,179 | 13,343.5 | 41 | 13.4 |
| `curie IN ('UNII:2SPH1IMO2V', 'PUBCHEM.COMPOUND:5957')` | 2 | 30,179 | 13,343.5 | 16,473 | 6,281.1 |
| `curie IN ('PUBCHEM.COMPOUND:5957', 'PUBCHEM.COMPOUND:2244')` | 2 | 30,179 | 13,343.5 | 16,455 | 6,275.9 |
| `=` for each of the 4, with `UNION ALL` | 4 | 15,156 | 14,032.0 | 86 | 31.7 |

## Running it again

With `<parquet>` the `duckdb/parquet/` directory of a build that has unsorted files (2026jul22 or
before):

```bash
uv run python docs/parquet-sort-order/scripts/measure_lookup_reads.py \
  "<parquet>/filename=SmallMolecule/Edge.parquet" curie \
  --values CHEBI:28939 UNII:2SPH1IMO2V PUBCHEM.COMPOUND:5957 PUBCHEM.COMPOUND:2244 \
  --also clique_leader=CHEBI:28939 --compendium-order --work-dir data/parquet-sort-order
```

Leave out `--compendium-order` for the "as exported" tables. `Node.parquet` takes the same values
without `--also`; `Clique.parquet` takes `clique_leader` as its column and the values
`CHEBI:28939 UNII:2SPH1IMO2V CHEBI:15422 CHEBI:15365`; and Gene takes
`NCBIGene:2538 NCBIGene:1017 ENSEMBL:ENSG00000131482`. SmallMolecule needs about 30 GB of free disk
in `--work-dir` for the sorted copy and DuckDB's spill files.

The tables are from the DuckDB in `uv.lock` when they were made. To measure another version, name
it: `uv run --with duckdb==2.0.1 python docs/parquet-sort-order/scripts/measure_lookup_reads.py ...`
