# Refreshing the vendored Biolink Model

Babel keeps a copy of the Biolink Model files it reads in
[`input_data/biolink_model/`](../../input_data/biolink_model/README.md), for the version
`config.yaml: biolink_version` names. `get_biolink_model_toolkit()` and `get_biolink_prefix_map()`
in `src/util.py` read that copy, so a build and the unit tests don't download the model from
GitHub. `babel-refresh-biolink-model` replaces it.

## Moving to a new Biolink Model release

First compare the release with the one Babel uses now:

```bash
uv run python releases/scripts/compare_biolink_versions.py v4.5.0 v4.6.0   # old, then new
```

It lists the prefixes each class gains and loses, and flags any that Babel writes. A prefix that a
class no longer registers is one `write_compendium()` drops, without failing the build, so deal with
it in the same change: [`sources/Orphanet/README.md`](../sources/Orphanet/README.md) is the worked
example. A prefix a class gains needs a look too when Babel renames a source's spelling *away* from
it: `config.yaml: disease_xref_prefixes` turned DOID's `ICD10CM:` into `ICD10:` until 4.6.0
registered `ICD10CM` as a vocabulary of its own, and the rename then put ICD-10-CM codes under WHO
ICD-10's prefix ([`sources/DOID/icd10cm/README.md`](../sources/DOID/icd10cm/README.md)).
`test_xref_prefix_map_never_renames_away_from_a_registered_prefix` (in
`tests/createcompendia/test_diseasephenotype.py`) fails on such an upgrade, as
`tests/test_extra_prefixes.py` does for a newly registered prefix in an extra-prefixes allowlist;
other pipelines' rename maps have no such check. A class marked `REORDERED` may change which
identifier its cliques prefer. The script also compares the prefix map, and with `--icrdf` the
information-content lookup. It takes release tags or full commit SHAs, as the refresh command does.

Then replace the vendored copy and run the unit tests:

```bash
uv run babel-refresh-biolink-model v4.6.0        # a release tag
uv run babel-refresh-biolink-model <40-char SHA> # or a commit
uv run pytest -m unit
```

The refresh command looks the release up with `gh api`, so it needs the
[`gh` CLI](https://cli.github.com/), logged in. That keeps it clear of the unauthenticated API's
limit of 60 requests an hour. It resolves the release's tag to a commit, downloads every vendored
file from that commit, writes `manifest.yaml` (which records when the release was published and the
commit made), and sets `config.yaml: biolink_version`. Pass `--no-config` to leave `config.yaml`
alone. It fails if the schema imports a file that `VENDORED_FILES` in `src/utils/biolink_model.py`
doesn't list, because a Toolkit built from the copy couldn't resolve that file without the network.

Several of the unit tests assert facts about the configured model, such as a class's
ancestors or `id_prefixes` (`tests/node/test_node_factory.py`), or that a prefix is still
unregistered for a class (`test_gard_not_in_biolink_disease_id_prefixes`). They fail on the pull
request that changes the version, which is the place to deal with a change in the model. Their
failure messages say what to update.

## Keeping up with Biolink and bmt

`tests/test_biolink_model_vendoring.py` has two kinds of test:

- **Unit tests**, run on every pull request. `config.yaml: biolink_version` must match the
  manifest, and every vendored file must match its SHA-256. The installed bmt must also build a
  Toolkit from the vendored files with the network refused. That last test catches a bmt upgrade
  that can't read the vendored model, or a model that the locked bmt can't read.

- **Network tests**, run weekly and before a build:
  - The vendored files must still match the release's tag on GitHub.
  - The vendored release must be the latest Biolink Model release. A vendored commit counts as
    current if it is no older than that release's commit. Release candidates (`v4.4.0-rc1`) don't
    count as releases. The test goes by the tag to spot them, because most aren't flagged as
    pre-releases on GitHub, which can then show one as the latest release.
  - The locked bmt must be the latest bmt on PyPI.

  The last two are reminders, not faults, and their failure messages give the release dates. They
  fail as soon as there is something newer, so that a Biolink Model or bmt update is taken up
  between builds rather than all at once before one. Move to the new Biolink Model with the command
  above. Upgrade bmt with `uv lock --upgrade-package bmt`. bmt sets a floor on the `biolink-model`
  PyPI package, and Babel doesn't read that package.
