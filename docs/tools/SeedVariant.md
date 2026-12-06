# Seeding a variant build (`babel-seed-variant`)

`babel-seed-variant` starts a variant build from a finished build's files, so that the variant
rebuilds only what differs. The variant that exists is the UMLS Level 0 build; the procedure it is
one step of is in [RunningBabel.md](../RunningBabel.md#building-the-umls-level-0-variant).

```bash
uv run babel-seed-variant --overlay config/level-0.yaml --dry-run
uv run babel-seed-variant --overlay config/level-0.yaml
```

A variant is `config.yaml` with an overlay laid over it (`src/utils/config_overlay.py`). The tool
reads both, and fills the overlay's `download_directory` and `output_directory` from
`config.yaml`'s.

## What it leaves out

The variant must not inherit any file that would come out differently, so these are not seeded:

- **Every output downstream of the rules the overlay changes.** The tool asks Snakemake:
  `snakemake --forcerun download_umls --summary` lists each output file with a plan, and every file
  whose plan is not `no update` is left out (`src/utils/snakemake_summary.py`). Nothing keeps a list
  of UMLS-dependent rules. `--rerun-from RULE …` names other rules for an overlay that changes
  another setting.
- **The `UMLS/` and `SNOMEDCT/` download directories**, whole. `UMLS/` also holds the downloaded zip
  and the unpacked release, which no rule declares, and `SNOMEDCT/labels` is written from
  `MRCONSO.RRF` (`UMLS_DERIVED_DOWNLOAD_DIRECTORIES` in `src/datahandlers/umls.py`).
- **What describes the base build's run**: `logs/`, `benchmarks/`, `reports/slurm/`, the two copies
  of the configuration, and the scratch `tmp_directory`.

`--list-left-out` prints each path. Anything Snakemake already considered missing or out of date in
the base build is left out as well, which costs the variant some rebuilding and nothing else.

Leaving the files out is what makes the variant rebuild them. Snakemake rebuilds an output that is
missing when something needs it, or that is older than an input, but not one whose input is merely
missing. A variant seeded with the base build's compendia and without its UMLS download would
report "Nothing to be done". `tests/utils/test_snakemake_summary.py` runs both cases on a miniature
workflow.

## How it copies

Files of 64 MiB or more are hard-linked; smaller ones are copied. Modification times are kept
either way, so Snakemake sees inherited files as exactly as current as they were.

A hard link costs no disk, and is safe for a declared output: Snakemake deletes a rule's outputs
before rerunning it, which removes the variant's name for the file and leaves the base build's. A
file that a rule rewrites in place without declaring it would be changed in both builds, and those
side files (metadata, markers) are small, which is why small files are copied.
`--link-min-mb` moves the threshold.

`--copy` copies everything. It is needed when the variant's directories are on another filesystem,
since a hard link cannot cross one, and costs the disk and time of a full copy.

## What it refuses

- A base build with no `reports/all_done`: it is unfinished or still running, and a file linked
  while it is being written is shared half-written. `--allow-unfinished` overrides this when nothing
  is writing to the base build.
- A target directory that exists and is not empty. Both targets are checked before either is
  touched.
- An overlay that leaves `download_directory` or `output_directory` unchanged, or a configuration
  whose `intermediate_directory` is outside its `output_directory`.

## After the variant build

`find babel_outputs_level0 -type f -links +1` lists the large files the finished variant still
shares with the base build: the ones it reused rather than rebuilt. None should be a compendium,
synonym file or export of a UMLS pipeline.
