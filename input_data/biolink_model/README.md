# Vendored Biolink Model

The files Babel reads from the [Biolink Model](https://github.com/biolink/biolink-model), for the
version `config.yaml: biolink_version` names, copied byte for byte from that release's tag:

- `biolink-model.yaml` and `attributes.yaml`, which it imports: the schema a bmt Toolkit is built
  from.
- `predicate_mapping.yaml`: loaded by the Toolkit too.
- `biolink_model_prefix_map.json`: the prefix map that turns IRIs into CURIEs
  (`get_biolink_prefix_map()`).
- `manifest.yaml`: the release and when it was published, the commit its tag pointed to and when
  it was made, each file's path in the biolink-model repository, and each file's SHA-256.

With these here, a build and the unit tests need no access to GitHub for the Biolink Model.
`src/utils/biolink_model.py` explains why they are vendored rather than taken from the
`biolink-model` PyPI package.

## Licence

The Biolink Model is licensed under the Apache License 2.0. `LICENSE` is the model's own licence
notice, and `LICENSE-2.0.txt` is the licence's full text. The files are unmodified.

The model's repository is not consistent about this: its `pyproject.toml`, and so the PyPI package,
says MIT, and `biolink-model.yaml`'s own `license:` field says CC0. `LICENSE` is Apache-2.0, as
[biolink/biolink-model#920](https://github.com/biolink/biolink-model/issues/920) decided, and it is
what this directory follows.
[biolink/biolink-model#1875](https://github.com/biolink/biolink-model/issues/1875) reports the
discrepancy; once it is resolved, refresh these files and update this section.

## Updating

Don't edit these files by hand. To move to another release, or to a commit:

```bash
uv run babel-refresh-biolink-model 4.4.6
uv run pytest -m unit
```

The command replaces the files and the manifest and sets `config.yaml: biolink_version`.
`tests/test_biolink_model_vendoring.py` fails when the two disagree, or when a file no longer
matches its SHA-256. A weekly network test fails when Biolink publishes a release newer than the
one vendored here. See [`docs/tools/BiolinkModel.md`](../../docs/tools/BiolinkModel.md).
